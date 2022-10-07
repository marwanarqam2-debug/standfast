"""Hire contracts: lifecycle, stock commitment and returns.

A hire moves through a small, strict lifecycle::

    draft -> reserved -> on_hire -> off_hired -> closed
      |          |
      +----------+-> cancelled

Draft hires promise nothing. Reserving commits stock: every line is
checked against derived availability inside the same ``BEGIN IMMEDIATE``
transaction that flips the status, so two reservations racing for the last
boards cannot both succeed. Returns account for every unit as returned,
damaged or lost; damaged and lost units move into those stock pools in the
same transaction, and the hire only leaves ``on_hire`` when every line is
fully accounted for.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.billing import chargeable_weeks, damage_charge, loss_charge, quote_hire
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.inspections import assert_no_open_critical_defects
from standfast.money import require_non_negative_cents
from standfast.pricing_resolve import resolve_rate
from standfast.receivables import outstanding_balance_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_positive_int,
    require_sku,
)

HIRE_STATUSES = ("draft", "reserved", "on_hire", "off_hired", "closed", "cancelled")

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("reserved", "cancelled"),
    "reserved": ("on_hire", "cancelled"),
    "on_hire": ("off_hired",),
    "off_hired": ("closed",),
    "closed": (),
    "cancelled": (),
}


def _hire_row(conn: sqlite3.Connection, hire_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
    if row is None:
        raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
    return row


def _lines(conn: sqlite3.Connection, hire_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT hl.*, c.sku, c.name AS component_name, c.replacement_cost_cents,"
        " hl.quantity - hl.returned_quantity - hl.damaged_quantity - hl.lost_quantity"
        "   AS outstanding"
        " FROM hire_lines hl JOIN components c ON c.id = hl.component_id"
        " WHERE hl.hire_id = ? ORDER BY c.sku",
        (hire_id,),
    )


def _check_transition(hire: Row, target: str) -> None:
    allowed = TRANSITIONS[str(hire["status"])]
    if target not in allowed:
        raise StateError(
            f"hire {hire['reference']} is {hire['status']} and cannot become {target}",
            code="hire_transition_invalid",
        )


def create_hire(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    start_date: date,
    expected_end_date: date,
    site_id: int | None = None,
    deposit_cents: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_date_range(
        start_date, expected_end_date, start_field="start date", end_field="expected end date"
    )
    require_non_negative_cents(deposit_cents, field="deposit")
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if customer["status"] != "active":
            raise ConflictError(
                f"customer {customer_id} is {customer['status']} and cannot take new hires",
                code="customer_not_active",
            )
        if site_id is not None:
            site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
            if int(site["customer_id"]) != customer_id:
                raise ValidationError(
                    f"site {site_id} belongs to customer {site['customer_id']}, "
                    f"not customer {customer_id}",
                    code="site_customer_mismatch",
                )
        cursor = conn.execute(
            "INSERT INTO hires (reference, customer_id, site_id, start_date,"
            " expected_end_date, deposit_cents, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                site_id,
                start_date.isoformat(),
                expected_end_date.isoformat(),
                deposit_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        hire_id = int(cursor.lastrowid or 0)
        reference = f"SF-{hire_id:06d}"
        conn.execute("UPDATE hires SET reference = ? WHERE id = ?", (reference, hire_id))
        db.audit(
            conn,
            actor=actor,
            action="hire.create",
            entity_type="hire",
            entity_id=hire_id,
            detail={"reference": reference, "customer_id": customer_id},
        )
        return _hire_row(conn, hire_id)


def add_line(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    sku: str,
    quantity: int,
    weekly_rate_cents: int | None = None,
) -> Row:
    """Add (or increase) a component line on a draft or reserved hire.

    On a reserved hire the extra quantity must be available right now; on a
    draft the check happens when the hire is reserved.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    if weekly_rate_cents is not None:
        require_non_negative_cents(weekly_rate_cents, field="weekly rate")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] not in ("draft", "reserved"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; lines can only change "
                "while draft or reserved",
                code="hire_lines_locked",
            )
        component = fetch_one(
            conn, "SELECT * FROM component_availability WHERE sku = ?", (clean_sku,)
        )
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if component["status"] != "active":
            raise ConflictError(
                f"component {clean_sku} is retired and cannot be hired",
                code="component_retired",
            )
        if hire["status"] == "reserved" and quantity > int(component["available"]):
            raise ConflictError(
                f"only {component['available']} unit(s) of {clean_sku} are available, "
                f"{quantity} requested",
                code="insufficient_stock",
            )
        pricing = resolve_rate(
            conn,
            customer_id=int(hire["customer_id"]),
            component=component,
            on_date=date.fromisoformat(str(hire["start_date"])),
            weeks=chargeable_weeks(
                date.fromisoformat(str(hire["start_date"])),
                date.fromisoformat(str(hire["expected_end_date"])),
            ),
            explicit_rate_cents=weekly_rate_cents,
        )
        rate = int(pricing["weekly_rate_cents"])
        existing_line = fetch_one(
            conn,
            "SELECT * FROM hire_lines WHERE hire_id = ? AND component_id = ?",
            (hire_id, component["id"]),
        )
        if existing_line is not None and int(existing_line["weekly_rate_cents"]) != rate:
            raise ConflictError(
                f"hire {hire['reference']} already has {clean_sku} at "
                f"{existing_line['weekly_rate_cents']} cents/week; adding at "
                f"{rate} would silently keep the old rate -- vary the line "
                "or remove and re-add it",
                code="hire_line_rate_conflict",
            )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (hire_id, component_id) DO UPDATE SET"
            " quantity = quantity + excluded.quantity",
            (hire_id, component["id"], quantity, rate),
        )
        db.audit(
            conn,
            actor=actor,
            action="hire.line_add",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "sku": clean_sku,
                "quantity": quantity,
                "weekly_rate_cents": rate,
                "pricing_source": pricing["source"],
            },
        )
        lines = _lines(conn, hire_id)
    return next(line for line in lines if line["sku"] == clean_sku)


def remove_line(db: Database, *, actor: str, hire_id: int, sku: str) -> None:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] not in ("draft", "reserved"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; lines can only be "
                "removed while draft or reserved",
                code="hire_lines_locked",
            )
        cursor = conn.execute(
            "DELETE FROM hire_lines WHERE hire_id = ? AND component_id ="
            " (SELECT id FROM components WHERE sku = ?)",
            (hire_id, clean_sku),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"hire {hire['reference']} has no line for {clean_sku}",
                code="hire_line_not_found",
            )
        db.audit(
            conn,
            actor=actor,
            action="hire.line_remove",
            entity_type="hire",
            entity_id=hire_id,
            detail={"sku": clean_sku},
        )


def reserve_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Commit stock for a draft hire, checking every line atomically.

    The credit check counts this hire's expected value plus what the
    customer already owes on issued invoices: a customer who has not
    paid for the last scaffold does not get another one on credit.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        _check_transition(hire, "reserved")
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (hire["customer_id"],))
        assert customer is not None
        if customer["status"] != "active":
            raise ConflictError(
                f"customer {hire['customer_id']} is {customer['status']} and cannot reserve hires",
                code="customer_not_active",
            )
        lines = _lines(conn, hire_id)
        if not lines:
            raise ValidationError(
                f"hire {hire['reference']} has no lines to reserve", code="hire_no_lines"
            )
        for line in lines:
            component = fetch_one(
                conn,
                "SELECT * FROM component_availability WHERE id = ?",
                (line["component_id"],),
            )
            assert component is not None
            if int(line["quantity"]) > int(component["available"]):
                raise ConflictError(
                    f"only {component['available']} unit(s) of {line['sku']} are "
                    f"available, {line['quantity']} requested on {hire['reference']}",
                    code="insufficient_stock",
                )
        credit_limit = int(customer["credit_limit_cents"])
        if credit_limit > 0:
            quote = quote_hire(
                [(str(x["sku"]), int(x["quantity"]), int(x["weekly_rate_cents"])) for x in lines],
                start=date.fromisoformat(str(hire["start_date"])),
                end=date.fromisoformat(str(hire["expected_end_date"])),
                deposit_cents=int(hire["deposit_cents"]),
            )
            outstanding = outstanding_balance_cents(conn, int(hire["customer_id"]))
            if quote.hire_total_cents + outstanding > credit_limit:
                raise ConflictError(
                    f"hire value {quote.hire_total_cents} cents plus unpaid invoice "
                    f"balance {outstanding} cents exceeds customer credit "
                    f"limit {credit_limit} cents",
                    code="credit_limit_exceeded",
                )
        conn.execute("UPDATE hires SET status = 'reserved' WHERE id = ?", (hire_id,))
        db.audit(
            conn,
            actor=actor,
            action="hire.reserve",
            entity_type="hire",
            entity_id=hire_id,
            detail={"reference": hire["reference"]},
        )
        return _hire_row(conn, hire_id)


def _transition(db: Database, *, actor: str, hire_id: int, target: str, action: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        _check_transition(hire, target)
        conn.execute("UPDATE hires SET status = ? WHERE id = ?", (target, hire_id))
        db.audit(
            conn,
            actor=actor,
            action=action,
            entity_type="hire",
            entity_id=hire_id,
            detail={"reference": hire["reference"], "from": hire["status"], "to": target},
        )
        return _hire_row(conn, hire_id)


def dispatch_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Reserved stock leaves the yard: the hire is now on hire."""
    return _transition(db, actor=actor, hire_id=hire_id, target="on_hire", action="hire.dispatch")


def cancel_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    return _transition(db, actor=actor, hire_id=hire_id, target="cancelled", action="hire.cancel")


def close_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Close an off-hired hire, unless a critical defect is still open."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        _check_transition(hire, "closed")
        assert_no_open_critical_defects(conn, hire)
        conn.execute("UPDATE hires SET status = 'closed' WHERE id = ?", (hire_id,))
        db.audit(
            conn,
            actor=actor,
            action="hire.close",
            entity_type="hire",
            entity_id=hire_id,
            detail={"reference": hire["reference"], "from": hire["status"], "to": "closed"},
        )
        return _hire_row(conn, hire_id)


def return_items(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    sku: str,
    returned: int = 0,
    damaged: int = 0,
    lost: int = 0,
    return_date: date | None = None,
) -> Row:
    """Account for units coming back (or not) on one hire line.

    Returns the updated line plus the damage/loss charges for this return
    and whether the hire is now fully accounted for (``off_hired``).
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    for field, value in (("returned", returned), ("damaged", damaged), ("lost", lost)):
        if value < 0:
            raise ValidationError(f"{field} quantity must not be negative", code="int_negative")
    if returned + damaged + lost == 0:
        raise ValidationError("a return must account for at least one unit", code="return_empty")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] != "on_hire":
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; returns need an on-hire hire",
                code="hire_not_on_hire",
            )
        lines = _lines(conn, hire_id)
        line = next((x for x in lines if x["sku"] == clean_sku), None)
        if line is None:
            raise NotFoundError(
                f"hire {hire['reference']} has no line for {clean_sku}",
                code="hire_line_not_found",
            )
        accounted = returned + damaged + lost
        if accounted > int(line["outstanding"]):
            raise ConflictError(
                f"return accounts for {accounted} unit(s) of {clean_sku} but only "
                f"{line['outstanding']} are outstanding on {hire['reference']}",
                code="return_exceeds_outstanding",
            )
        conn.execute(
            "UPDATE hire_lines SET returned_quantity = returned_quantity + ?,"
            " damaged_quantity = damaged_quantity + ?, lost_quantity = lost_quantity + ?"
            " WHERE id = ?",
            (returned, damaged, lost, line["id"]),
        )
        if damaged or lost:
            conn.execute(
                "UPDATE components SET stock_damaged = stock_damaged + ?,"
                " stock_lost = stock_lost + ? WHERE id = ?",
                (damaged, lost, line["component_id"]),
            )
        charges = damage_charge(
            damaged_quantity=damaged,
            replacement_cost_cents=int(line["replacement_cost_cents"]),
        ) + loss_charge(
            lost_quantity=lost, replacement_cost_cents=int(line["replacement_cost_cents"])
        )
        remaining = fetch_one(
            conn,
            "SELECT COALESCE(SUM(quantity - returned_quantity - damaged_quantity"
            " - lost_quantity), 0) AS outstanding FROM hire_lines WHERE hire_id = ?",
            (hire_id,),
        )
        fully_returned = remaining is not None and int(remaining["outstanding"]) == 0
        if fully_returned:
            conn.execute(
                "UPDATE hires SET status = 'off_hired', actual_end_date = ? WHERE id = ?",
                ((return_date or date.today()).isoformat(), hire_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="hire.return",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "sku": clean_sku,
                "returned": returned,
                "damaged": damaged,
                "lost": lost,
                "charges_cents": charges,
            },
        )
        updated = next(x for x in _lines(conn, hire_id) if x["sku"] == clean_sku)
    updated["charges_cents"] = charges
    updated["hire_status"] = "off_hired" if fully_returned else "on_hire"
    return updated


def get_hire(db: Database, hire_id: int) -> Row:
    with db.read() as conn:
        hire = _hire_row(conn, hire_id)
        hire["lines"] = _lines(conn, hire_id)
        customer = fetch_one(
            conn, "SELECT name FROM customers WHERE id = ?", (hire["customer_id"],)
        )
        hire["customer_name"] = customer["name"] if customer else None
    return hire


def list_hires(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    if status is not None and status not in HIRE_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(HIRE_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT h.*, c.name AS customer_name FROM hires h"
            " JOIN customers c ON c.id = h.customer_id"
            " WHERE (? IS NULL OR h.status = ?) AND (? IS NULL OR h.customer_id = ?)"
            " ORDER BY h.id",
            (status, status, customer_id, customer_id),
        )


def overdue_hires(db: Database, *, as_of: date) -> list[Row]:
    """On-hire hires past their expected end date, most overdue first."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT h.*, c.name AS customer_name FROM hires h"
            " JOIN customers c ON c.id = h.customer_id"
            " WHERE h.status = 'on_hire' AND h.expected_end_date < ?"
            " ORDER BY h.expected_end_date, h.id",
            (as_of.isoformat(),),
        )
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["expected_end_date"]))).days
    return rows
