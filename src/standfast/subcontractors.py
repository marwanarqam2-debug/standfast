"""Subcontractors: firms the yard buys labour from.

Insurance and certification expiry dates are the gate: a firm
whose insurance has lapsed (or was never recorded) cannot take new
work orders. That check lives here so work-order issue, reports
and the board all read the same answer.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    clean_email,
    optional_text,
    require_actor,
    require_text,
)

SUBCONTRACTOR_STATUSES = ("active", "suspended")


def _decorate(row: Row, as_of: date) -> Row:
    insurance = row["insurance_expires_on"]
    row["insurance_state"] = (
        "unrecorded"
        if insurance is None
        else "expired"
        if str(insurance) < as_of.isoformat()
        else "current"
    )
    certification = row["certification_expires_on"]
    row["certification_state"] = (
        "unrecorded"
        if certification is None
        else "expired"
        if str(certification) < as_of.isoformat()
        else "current"
    )
    return row


def subcontractor_row(conn: sqlite3.Connection, subcontractor_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM subcontractors WHERE id = ?",
        (subcontractor_id,),
        f"subcontractor {subcontractor_id} does not exist",
        code="subcontractor_not_found",
    )


def create_subcontractor(
    db: Database,
    *,
    actor: str,
    name: str,
    trade: str,
    day_rate_cents: int = 0,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    insurance_expires_on: date | None = None,
    certification: str | None = None,
    certification_expires_on: date | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="subcontractor name")
    clean_trade = require_text(trade, field="trade", max_length=100)
    require_non_negative_cents(day_rate_cents, field="day rate")
    if certification_expires_on is not None and not certification:
        raise ValidationError(
            "a certification expiry needs the certification named",
            code="subcontractor_certification_invalid",
        )
    with db.transaction() as conn:
        duplicate = fetch_one(
            conn,
            "SELECT id FROM subcontractors WHERE name = ? AND trade = ? AND status = 'active'",
            (clean_name, clean_trade),
        )
        if duplicate is not None:
            raise ConflictError(
                f"{clean_name} ({clean_trade}) is already recorded as"
                f" subcontractor {duplicate['id']}",
                code="subcontractor_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO subcontractors (reference, name, trade, contact_name, email,"
            " phone, day_rate_cents, insurance_expires_on, certification,"
            " certification_expires_on, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                clean_trade,
                optional_text(contact_name, field="contact name"),
                clean_email(email),
                optional_text(phone, field="phone", max_length=50),
                day_rate_cents,
                insurance_expires_on.isoformat() if insurance_expires_on else None,
                optional_text(certification, field="certification", max_length=100),
                certification_expires_on.isoformat() if certification_expires_on else None,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        subcontractor_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "subcontractors", subcontractor_id, "SUB")
        db.audit(
            conn,
            actor,
            "subcontractor.create",
            "subcontractor",
            subcontractor_id,
            {"reference": reference, "name": clean_name, "trade": clean_trade},
        )
        return _decorate(subcontractor_row(conn, subcontractor_id), date.today())


def get_subcontractor(db: Database, subcontractor_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        row = _decorate(subcontractor_row(conn, subcontractor_id), as_of or date.today())
        row["work_orders"] = fetch_all(
            conn,
            "SELECT * FROM subcontractor_work_orders WHERE subcontractor_id = ? ORDER BY id",
            (subcontractor_id,),
        )
        row["invoices"] = fetch_all(
            conn,
            "SELECT * FROM subcontractor_invoices WHERE subcontractor_id = ? ORDER BY id",
            (subcontractor_id,),
        )
        row["framework_rates"] = fetch_all(
            conn,
            "SELECT * FROM subcontractor_rates WHERE subcontractor_id = ?"
            " ORDER BY rate_kind, valid_from, id",
            (subcontractor_id,),
        )
        row["capacity"] = fetch_all(
            conn,
            "SELECT * FROM subcontractor_capacity WHERE subcontractor_id = ?"
            " ORDER BY capacity_date",
            (subcontractor_id,),
        )
        row["defects"] = fetch_all(
            conn,
            "SELECT * FROM subcontractor_defects WHERE subcontractor_id = ? ORDER BY raised_on, id",
            (subcontractor_id,),
        )
    return row


def list_subcontractors(
    db: Database,
    *,
    status: str | None = None,
    trade: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    rows = filtered_rows(
        db,
        "SELECT * FROM subcontractors",
        filters={
            "status = ?": choice_or_none(status, SUBCONTRACTOR_STATUSES, field="status"),
            "trade = ?": require_text(trade, field="trade", max_length=100)
            if trade is not None
            else None,
        },
        suffix=" ORDER BY name, id",
    )
    return [_decorate(row, as_of or date.today()) for row in rows]


def update_subcontractor(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    day_rate_cents: int | None = None,
    insurance_expires_on: date | None = None,
    certification: str | None = None,
    certification_expires_on: date | None = None,
    email: str | None = None,
    phone: str | None = None,
) -> Row:
    actor = require_actor(actor)
    updates: list[str] = []
    params: list[object] = []
    if day_rate_cents is not None:
        require_non_negative_cents(day_rate_cents, field="day rate")
        updates.append("day_rate_cents = ?")
        params.append(day_rate_cents)
    if insurance_expires_on is not None:
        updates.append("insurance_expires_on = ?")
        params.append(insurance_expires_on.isoformat())
    if certification is not None:
        updates.append("certification = ?")
        params.append(require_text(certification, field="certification", max_length=100))
    if certification_expires_on is not None:
        updates.append("certification_expires_on = ?")
        params.append(certification_expires_on.isoformat())
    if email is not None:
        updates.append("email = ?")
        params.append(clean_email(email))
    if phone is not None:
        updates.append("phone = ?")
        params.append(optional_text(phone, field="phone", max_length=50))
    if not updates:
        raise ValidationError("nothing to update", code="subcontractor_update_empty")
    with db.transaction() as conn:
        row = subcontractor_row(conn, subcontractor_id)
        conn.execute(
            f"UPDATE subcontractors SET {', '.join(updates)} WHERE id = ?",  # noqa: S608
            (*params, subcontractor_id),
        )
        db.audit(
            conn,
            actor,
            "subcontractor.update",
            "subcontractor",
            subcontractor_id,
            {"reference": row["reference"], "fields": len(updates)},
        )
        return _decorate(subcontractor_row(conn, subcontractor_id), date.today())


def suspend_subcontractor(db: Database, *, actor: str, subcontractor_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="suspend reason")
    with db.transaction() as conn:
        row = subcontractor_row(conn, subcontractor_id)
        if row["status"] == "suspended":
            raise StateError(
                f"{row['reference']} is already suspended",
                code="subcontractor_already_suspended",
            )
        open_orders = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM subcontractor_work_orders"
            " WHERE subcontractor_id = ? AND status IN ('issued', 'in_progress')",
            (subcontractor_id,),
        )
        if open_orders is not None and int(open_orders["n"]) > 0:
            raise StateError(
                f"{row['reference']} has {open_orders['n']} open work order(s);"
                " complete or cancel them before suspending",
                code="subcontractor_open_work_orders",
            )
        conn.execute(
            "UPDATE subcontractors SET status = 'suspended' WHERE id = ?",
            (subcontractor_id,),
        )
        db.audit(
            conn,
            actor,
            "subcontractor.suspend",
            "subcontractor",
            subcontractor_id,
            {"reference": row["reference"], "reason": clean_reason},
        )
        return _decorate(subcontractor_row(conn, subcontractor_id), date.today())


def require_workable(row: Row, *, on_date: date) -> None:
    """Gate for new work: active, insured on the scheduled date."""
    if row["status"] != "active":
        raise StateError(
            f"{row['reference']} {row['name']} is suspended; no new work orders",
            code="subcontractor_suspended",
        )
    insurance = row["insurance_expires_on"]
    if insurance is None:
        raise StateError(
            f"{row['reference']} {row['name']} has no insurance expiry recorded;"
            " record cover before issuing work",
            code="subcontractor_insurance_unrecorded",
        )
    if str(insurance) < on_date.isoformat():
        raise StateError(
            f"{row['reference']} {row['name']} insurance expired {insurance},"
            f" before the scheduled {on_date.isoformat()}",
            code="subcontractor_insurance_expired",
        )
