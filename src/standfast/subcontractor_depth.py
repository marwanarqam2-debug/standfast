"""Subcontractor depth: framework rates, capacity, defects.

Rates carry a validity window and overlapping windows for the
same rate are refused, so "the rate on that date" always has at
most one answer. Capacity is a statement, not a booking: the
calendar compares it with issued work and names overcommitment
instead of hiding it. Defects are raised against a work order
and resolved with a stated resolution; the scorecard reads them.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.subcontractor_work import issue_work_order
from standfast.subcontractors import _subcontractor_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

RATE_KINDS = ("day", "hour", "job")
RATE_STATUSES = ("active", "retired")
DEFECT_SEVERITIES = ("minor", "major", "critical")
DEFECT_STATUSES = ("open", "resolved")


def _rate_row(conn: sqlite3.Connection, rate_id: int) -> Row:
    return require_row(
        conn,
        "SELECT r.*, s.name AS subcontractor_name FROM subcontractor_rates r"
        " JOIN subcontractors s ON s.id = r.subcontractor_id WHERE r.id = ?",
        (rate_id,),
        f"subcontractor rate {rate_id} does not exist",
        code="sub_rate_not_found",
    )


def add_rate(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    rate_kind: str,
    description: str,
    rate_cents: int,
    valid_from: date,
    valid_to: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(rate_kind, RATE_KINDS, field="rate kind")
    clean_description = require_text(description, field="rate description", max_length=200)
    require_non_negative_cents(rate_cents, field="rate")
    if rate_cents == 0:
        raise ValidationError("a framework rate must be positive", code="sub_rate_invalid")
    if valid_to is not None and valid_to < valid_from:
        raise ValidationError("rate validity ends before it starts", code="sub_rate_dates_invalid")
    with db.transaction() as conn:
        _subcontractor_row(conn, subcontractor_id)
        overlap = fetch_one(
            conn,
            "SELECT id FROM subcontractor_rates WHERE subcontractor_id = ?"
            " AND rate_kind = ? AND description = ? AND status = 'active'"
            " AND valid_from <= COALESCE(?, '9999-12-31')"
            " AND COALESCE(valid_to, '9999-12-31') >= ?",
            (
                subcontractor_id,
                clean_kind,
                clean_description,
                valid_to.isoformat() if valid_to else None,
                valid_from.isoformat(),
            ),
        )
        if overlap is not None:
            raise ConflictError(
                f"rate {overlap['id']} already covers part of that window for"
                f" {clean_kind} rate {clean_description!r}; retire it or narrow"
                " the window",
                code="sub_rate_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO subcontractor_rates (subcontractor_id, rate_kind,"
            " description, rate_cents, valid_from, valid_to, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                subcontractor_id,
                clean_kind,
                clean_description,
                rate_cents,
                valid_from.isoformat(),
                valid_to.isoformat() if valid_to else None,
                actor,
                db.now_iso(),
            ),
        )
        rate_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "sub_rate.add",
            "subcontractor_rate",
            rate_id,
            {
                "subcontractor_id": subcontractor_id,
                "rate_kind": clean_kind,
                "description": clean_description,
                "rate_cents": rate_cents,
                "valid_from": valid_from.isoformat(),
                "valid_to": valid_to.isoformat() if valid_to else None,
            },
        )
        return _rate_row(conn, rate_id)


def list_rates(
    db: Database,
    *,
    subcontractor_id: int | None = None,
    status: str | None = None,
    rate_kind: str | None = None,
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT r.*, s.name AS subcontractor_name FROM subcontractor_rates r"
        " JOIN subcontractors s ON s.id = r.subcontractor_id",
        filters={
            "r.subcontractor_id = ?": subcontractor_id,
            "r.status = ?": choice_or_none(status, RATE_STATUSES, field="rate status"),
            "r.rate_kind = ?": choice_or_none(rate_kind, RATE_KINDS, field="rate kind"),
        },
        suffix=" ORDER BY s.name, r.rate_kind, r.valid_from, r.id",
    )


def retire_rate(db: Database, *, actor: str, rate_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        rate = _rate_row(conn, rate_id)
        require_status(
            rate,
            ("active",),
            f"rate {rate_id} is {rate['status']}; only an active rate can retire",
            code="sub_rate_state_invalid",
        )
        conn.execute("UPDATE subcontractor_rates SET status = 'retired' WHERE id = ?", (rate_id,))
        db.audit(
            conn,
            actor,
            "sub_rate.retire",
            "subcontractor_rate",
            rate_id,
            {"subcontractor_id": int(rate["subcontractor_id"])},
        )
        return _rate_row(conn, rate_id)


def rate_lookup(
    db: Database,
    *,
    subcontractor_id: int,
    rate_kind: str,
    on_date: date,
    description: str | None = None,
) -> Row:
    """The framework rate covering a date, or an explicit absence."""
    clean_kind = require_choice(rate_kind, RATE_KINDS, field="rate kind")
    with db.read() as conn:
        _subcontractor_row(conn, subcontractor_id)
        rows = fetch_all(
            conn,
            "SELECT * FROM subcontractor_rates WHERE subcontractor_id = ?"
            " AND rate_kind = ? AND status = 'active' AND valid_from <= ?"
            " AND (valid_to IS NULL OR valid_to >= ?)"
            " AND (? IS NULL OR description = ?) ORDER BY description, id",
            (
                subcontractor_id,
                clean_kind,
                on_date.isoformat(),
                on_date.isoformat(),
                description,
                description,
            ),
        )
    return {
        "subcontractor_id": subcontractor_id,
        "rate_kind": clean_kind,
        "on_date": on_date.isoformat(),
        "description": description,
        "found": bool(rows),
        "rates": rows,
        "exit_code": 0 if rows else 1,
    }


def set_capacity(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    capacity_date: date,
    crews_available: int,
    notes: str | None = None,
) -> Row:
    """State (or restate) crews available on a date; audited either way."""
    actor = require_actor(actor)
    if isinstance(crews_available, bool) or not 0 <= crews_available <= 100:
        raise ValidationError(
            f"crews available must be 0-100, not {crews_available}",
            code="sub_capacity_invalid",
        )
    with db.transaction() as conn:
        _subcontractor_row(conn, subcontractor_id)
        existing = fetch_one(
            conn,
            "SELECT * FROM subcontractor_capacity WHERE subcontractor_id = ? AND capacity_date = ?",
            (subcontractor_id, capacity_date.isoformat()),
        )
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO subcontractor_capacity (subcontractor_id, capacity_date,"
                " crews_available, notes, recorded_by, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    subcontractor_id,
                    capacity_date.isoformat(),
                    crews_available,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                    db.now_iso(),
                ),
            )
            capacity_id = int(cursor.lastrowid or 0)
            previous = None
        else:
            capacity_id = int(existing["id"])
            previous = int(existing["crews_available"])
            conn.execute(
                "UPDATE subcontractor_capacity SET crews_available = ?, notes = ?,"
                " recorded_by = ?, updated_at = ? WHERE id = ?",
                (
                    crews_available,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                    capacity_id,
                ),
            )
        db.audit(
            conn,
            actor,
            "sub_capacity.set",
            "subcontractor_capacity",
            capacity_id,
            {
                "subcontractor_id": subcontractor_id,
                "capacity_date": capacity_date.isoformat(),
                "crews_available": crews_available,
                "previous_crews_available": previous,
            },
        )
        return require_row(
            conn,
            "SELECT c.*, s.name AS subcontractor_name FROM subcontractor_capacity c"
            " JOIN subcontractors s ON s.id = c.subcontractor_id WHERE c.id = ?",
            (capacity_id,),
            "capacity row missing",
            code="sub_capacity_not_found",
        )


def capacity_calendar(db: Database, *, date_from: date, date_to: date) -> Row:
    """Stated capacity beside issued work, per firm per date.

    Each issued or in-progress work order scheduled that date
    consumes one crew. Where no capacity was stated the row says
    so -- unstated is not zero, and not infinite either.
    """
    if date_to < date_from:
        raise ValidationError("date range ends before it starts", code="sub_capacity_range")
    if (date_to - date_from).days > 92:
        raise ValidationError("capacity calendar spans at most 93 days", code="sub_capacity_range")
    with db.read() as conn:
        capacity = fetch_all(
            conn,
            "SELECT c.*, s.name AS subcontractor_name FROM subcontractor_capacity c"
            " JOIN subcontractors s ON s.id = c.subcontractor_id"
            " WHERE c.capacity_date BETWEEN ? AND ?",
            (date_from.isoformat(), date_to.isoformat()),
        )
        work = fetch_all(
            conn,
            "SELECT w.subcontractor_id, s.name AS subcontractor_name,"
            " w.scheduled_date, COUNT(*) AS orders"
            " FROM subcontractor_work_orders w"
            " JOIN subcontractors s ON s.id = w.subcontractor_id"
            " WHERE w.scheduled_date BETWEEN ? AND ?"
            " AND w.status IN ('issued', 'in_progress')"
            " GROUP BY w.subcontractor_id, w.scheduled_date",
            (date_from.isoformat(), date_to.isoformat()),
        )
    rows: dict[tuple[int, str], Row] = {}
    for row in capacity:
        rows[(int(row["subcontractor_id"]), str(row["capacity_date"]))] = {
            "subcontractor_id": int(row["subcontractor_id"]),
            "subcontractor_name": row["subcontractor_name"],
            "date": row["capacity_date"],
            "crews_available": int(row["crews_available"]),
            "capacity_stated": True,
            "work_orders": 0,
        }
    for row in work:
        key = (int(row["subcontractor_id"]), str(row["scheduled_date"]))
        entry = rows.setdefault(
            key,
            {
                "subcontractor_id": int(row["subcontractor_id"]),
                "subcontractor_name": row["subcontractor_name"],
                "date": row["scheduled_date"],
                "crews_available": None,
                "capacity_stated": False,
                "work_orders": 0,
            },
        )
        entry["work_orders"] = int(row["orders"])
    calendar = sorted(rows.values(), key=lambda r: (str(r["date"]), str(r["subcontractor_name"])))
    for entry in calendar:
        entry["overcommitted"] = bool(
            entry["capacity_stated"] and int(entry["work_orders"]) > int(entry["crews_available"])
        )
        entry["headroom_crews"] = (
            int(entry["crews_available"]) - int(entry["work_orders"])
            if entry["capacity_stated"]
            else None
        )
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "days": (date_to - date_from).days + 1,
        "calendar": calendar,
        "overcommitted": sum(1 for entry in calendar if entry["overcommitted"]),
        "unstated_with_work": sum(
            1 for entry in calendar if not entry["capacity_stated"] and entry["work_orders"]
        ),
        "exit_code": 1 if any(entry["overcommitted"] for entry in calendar) else 0,
    }


def _defect_row(conn: sqlite3.Connection, defect_id: int) -> Row:
    return require_row(
        conn,
        "SELECT d.*, s.name AS subcontractor_name,"
        " w.reference AS work_order_reference FROM subcontractor_defects d"
        " JOIN subcontractors s ON s.id = d.subcontractor_id"
        " JOIN subcontractor_work_orders w ON w.id = d.work_order_id"
        " WHERE d.id = ?",
        (defect_id,),
        f"subcontractor defect {defect_id} does not exist",
        code="sub_defect_not_found",
    )


def raise_defect(
    db: Database,
    *,
    actor: str,
    work_order_id: int,
    severity: str,
    description: str,
    raised_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_severity = require_choice(severity, DEFECT_SEVERITIES, field="defect severity")
    clean_description = require_text(description, field="defect description", max_length=1000)
    with db.transaction() as conn:
        order = require_row(
            conn,
            "SELECT * FROM subcontractor_work_orders WHERE id = ?",
            (work_order_id,),
            f"work order {work_order_id} does not exist",
            code="work_order_not_found",
        )
        if order["status"] == "cancelled":
            raise StateError(
                f"{order['reference']} is cancelled; defects belong to live or completed work",
                code="sub_defect_order_cancelled",
            )
        cursor = conn.execute(
            "INSERT INTO subcontractor_defects (subcontractor_id, work_order_id,"
            " severity, description, raised_by, raised_on, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                int(order["subcontractor_id"]),
                work_order_id,
                clean_severity,
                clean_description,
                actor,
                raised_on.isoformat(),
                db.now_iso(),
            ),
        )
        defect_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "sub_defect.raise",
            "subcontractor_defect",
            defect_id,
            {
                "work_order_id": work_order_id,
                "subcontractor_id": int(order["subcontractor_id"]),
                "severity": clean_severity,
            },
        )
        return _defect_row(conn, defect_id)


def resolve_defect(
    db: Database, *, actor: str, defect_id: int, resolved_on: date, resolution: str
) -> Row:
    actor = require_actor(actor)
    clean_resolution = require_text(resolution, field="resolution", max_length=1000)
    with db.transaction() as conn:
        defect = _defect_row(conn, defect_id)
        require_status(
            defect,
            ("open",),
            f"defect {defect_id} is {defect['status']}; only an open defect resolves",
            code="sub_defect_state_invalid",
        )
        if resolved_on.isoformat() < str(defect["raised_on"]):
            raise ValidationError(
                "resolution cannot predate the defect being raised",
                code="sub_defect_dates_invalid",
            )
        conn.execute(
            "UPDATE subcontractor_defects SET status = 'resolved', resolved_by = ?,"
            " resolved_on = ?, resolution = ? WHERE id = ?",
            (actor, resolved_on.isoformat(), clean_resolution, defect_id),
        )
        db.audit(
            conn,
            actor,
            "sub_defect.resolve",
            "subcontractor_defect",
            defect_id,
            {"resolved_on": resolved_on.isoformat()},
        )
        return _defect_row(conn, defect_id)


def list_defects(
    db: Database,
    *,
    subcontractor_id: int | None = None,
    status: str | None = None,
    severity: str | None = None,
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT d.*, s.name AS subcontractor_name,"
        " w.reference AS work_order_reference FROM subcontractor_defects d"
        " JOIN subcontractors s ON s.id = d.subcontractor_id"
        " JOIN subcontractor_work_orders w ON w.id = d.work_order_id",
        filters={
            "d.subcontractor_id = ?": subcontractor_id,
            "d.status = ?": choice_or_none(status, DEFECT_STATUSES, field="defect status"),
            "d.severity = ?": choice_or_none(severity, DEFECT_SEVERITIES, field="severity"),
        },
        suffix=" ORDER BY d.raised_on, d.id",
    )


def capacity_horizon(db: Database, *, as_of: date, days: int = 14) -> Row:
    """The calendar from a date, for reminders and the board."""
    if not 1 <= days <= 93:
        raise ValidationError("horizon must be 1-93 days", code="sub_capacity_range")
    return capacity_calendar(db, date_from=as_of, date_to=as_of + timedelta(days=days - 1))


def issue_from_rate(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    rate_kind: str,
    description: str,
    quantity: int,
    scheduled_date: date,
    hire_id: int | None = None,
    job_id: int | None = None,
    work_description: str | None = None,
) -> Row:
    """Issue a work order priced from the framework rate.

    The agreed price is rate x quantity, exact cents, frozen on
    the order like any other agreed price; the rate it came from
    is named in the description and audit detail so the three-way
    match can be explained later. No covering rate refuses --
    a guessed price is worse than no order.
    """
    actor = require_actor(actor)
    if isinstance(quantity, bool) or not 1 <= quantity <= 1000:
        raise ValidationError(
            f"quantity must be 1-1000, not {quantity}", code="sub_rate_quantity_invalid"
        )
    lookup = rate_lookup(
        db,
        subcontractor_id=subcontractor_id,
        rate_kind=rate_kind,
        on_date=scheduled_date,
        description=description,
    )
    if not lookup["found"]:
        raise StateError(
            f"no active {rate_kind} framework rate {description!r} covers"
            f" {scheduled_date.isoformat()} for subcontractor {subcontractor_id}",
            code="sub_rate_not_found",
        )
    rate = lookup["rates"][0]
    agreed = int(rate["rate_cents"]) * quantity
    label = work_description or description
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=subcontractor_id,
        description=(
            f"{label} ({quantity} x {rate_kind} rate {description!r} at {rate['rate_cents']} cents)"
        ),
        agreed_price_cents=agreed,
        scheduled_date=scheduled_date,
        hire_id=hire_id,
        job_id=job_id,
    )
    order["framework_rate_id"] = int(rate["id"])
    order["framework_rate_cents"] = int(rate["rate_cents"])
    order["quantity"] = quantity
    return order
