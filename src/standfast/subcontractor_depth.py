"""Subcontractor depth: framework rates and defects.

Rates carry a validity window and overlapping windows for the
same rate are refused, so "the rate on that date" always has at
most one answer. Defects are raised against a work order and
resolved with a stated resolution; the scorecard reads them.
Capacity statements live in :mod:`standfast.subcontractor_capacity`.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.subcontractor_work import issue_work_order
from standfast.subcontractors import subcontractor_row
from standfast.validate import (
    choice_or_none,
    require_actor,
    require_choice,
    require_date_not_before,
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
        subcontractor_row(conn, subcontractor_id)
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
        subcontractor_row(conn, subcontractor_id)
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
        require_date_not_before(
            resolved_on,
            defect["raised_on"],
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


def rate_expiry_report(db: Database, *, as_of: date, within_days: int = 30) -> Row:
    """Active framework rates expiring soon, or already expired.

    A rate whose window has ended but was never retired still
    sits in the table; it no longer covers lookups, and this
    report names it so the framework can be renewed or retired
    deliberately.
    """
    if not 0 <= within_days <= 365:
        raise ValidationError("within-days must be 0-365", code="sub_rate_expiry_invalid")
    horizon = as_of + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT r.*, s.name AS subcontractor_name FROM subcontractor_rates r"
            " JOIN subcontractors s ON s.id = r.subcontractor_id"
            " WHERE r.status = 'active' AND r.valid_to IS NOT NULL"
            " AND r.valid_to <= ? ORDER BY r.valid_to, s.name, r.id",
            (horizon.isoformat(),),
        )
    for row in rows:
        row["state"] = "expired" if str(row["valid_to"]) < as_of.isoformat() else "expiring"
        row["days_left"] = (date.fromisoformat(str(row["valid_to"])) - as_of).days
    return {
        "as_of": as_of.isoformat(),
        "within_days": within_days,
        "rates": rows,
        "expired": sum(1 for row in rows if row["state"] == "expired"),
        "expiring": sum(1 for row in rows if row["state"] == "expiring"),
        "exit_code": 1 if any(row["state"] == "expired" for row in rows) else 0,
    }
