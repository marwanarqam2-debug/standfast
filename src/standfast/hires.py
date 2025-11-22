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

from standfast.billing import chargeable_weeks, quote_hire
from standfast.contracts import contract_price_list_id, require_live_contract
from standfast.credit import credit_advisory
from standfast.customers import require_site_for_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.inspections import assert_no_open_critical_defects
from standfast.money import require_non_negative_cents
from standfast.pricing_resolve import resolve_rate
from standfast.receivables import outstanding_balance_cents
from standfast.references import assign_reference
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_positive_int,
    require_sku,
    require_status,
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


def hire_row(conn: sqlite3.Connection, hire_id: int) -> Row:
    """The hire with ``hire_id`` or a typed not-found; one home.

    A dozen services carried the same fetch-or-raise copy; they
    call this instead, so the error code cannot drift.
    """
    return require_row(
        conn,
        "SELECT * FROM hires WHERE id = ?",
        (hire_id,),
        f"hire {hire_id} does not exist",
        code="hire_not_found",
    )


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
    contract_id: int | None = None,
    design_id: int | None = None,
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
            require_site_for_customer(conn, site_id=site_id, customer_id=customer_id)
        if contract_id is not None:
            require_live_contract(
                conn, contract_id=contract_id, customer_id=customer_id, on_date=start_date
            )
        cursor = conn.execute(
            "INSERT INTO hires (reference, customer_id, site_id, start_date,"
            " expected_end_date, deposit_cents, notes, created_by, created_at,"
            " contract_id, design_id)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                site_id,
                start_date.isoformat(),
                expected_end_date.isoformat(),
                deposit_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
                contract_id,
                design_id,
            ),
        )
        hire_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "hires", hire_id, "SF")
        db.audit(
            conn,
            actor,
            "hire.create",
            "hire",
            hire_id,
            {"reference": reference, "customer_id": customer_id, "contract_id": contract_id},
        )
        return hire_row(conn, hire_id)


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
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            ("draft", "reserved"),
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
        contract_list_id = contract_price_list_id(conn, hire["contract_id"])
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
            price_list_id_override=contract_list_id,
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
            actor,
            "hire.line_add",
            "hire",
            hire_id,
            {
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
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            ("draft", "reserved"),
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
        db.audit(conn, actor, "hire.line_remove", "hire", hire_id, {"sku": clean_sku})


def check_hire_credit(conn: sqlite3.Connection, hire: Row, *, end: date) -> None:
    """Refuse when hire value plus unpaid invoices exceed the limit.

    One home for the rule reservation and extension both enforce:
    the hire is quoted to ``end`` at its snapshotted line rates,
    and what the customer already owes on issued invoices counts
    against the same limit. A zero limit means no limit configured.
    """
    customer = fetch_required(conn, "SELECT * FROM customers WHERE id = ?", (hire["customer_id"],))
    credit_limit = int(customer["credit_limit_cents"])
    if credit_limit <= 0:
        return
    lines = _lines(conn, int(hire["id"]))
    if not lines:
        return
    quote = quote_hire(
        [(str(x["sku"]), int(x["quantity"]), int(x["weekly_rate_cents"])) for x in lines],
        start=date.fromisoformat(str(hire["start_date"])),
        end=end,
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


def reserve_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Commit stock for a draft hire, checking every line atomically.

    The credit check counts this hire's expected value plus what the
    customer already owes on issued invoices: a customer who has not
    paid for the last scaffold does not get another one on credit.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        _check_transition(hire, "reserved")
        customer = fetch_required(
            conn, "SELECT * FROM customers WHERE id = ?", (hire["customer_id"],)
        )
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
            component = fetch_required(
                conn,
                "SELECT * FROM component_availability WHERE id = ?",
                (line["component_id"],),
            )
            if int(line["quantity"]) > int(component["available"]):
                raise ConflictError(
                    f"only {component['available']} unit(s) of {line['sku']} are "
                    f"available, {line['quantity']} requested on {hire['reference']}",
                    code="insufficient_stock",
                )
        check_hire_credit(conn, hire, end=date.fromisoformat(str(hire["expected_end_date"])))
        advisory = credit_advisory(
            conn,
            int(hire["customer_id"]),
            as_of=date.fromisoformat(str(hire["start_date"])),
        )
        if (
            advisory is not None
            and advisory["band"] == "poor"
            and int(setting_value(db, "credit.block_poor_score")) == 1
        ):
            raise ConflictError(
                f"customer credit band is poor (score {advisory['score']}) and "
                "credit.block_poor_score is on; refusing to reserve",
                code="credit_score_poor",
            )
        conn.execute("UPDATE hires SET status = 'reserved' WHERE id = ?", (hire_id,))
        db.audit(
            conn,
            actor,
            "hire.reserve",
            "hire",
            hire_id,
            {"reference": hire["reference"], "credit_advisory": advisory},
        )
        reserved = hire_row(conn, hire_id)
        reserved["credit_advisory"] = advisory
        return reserved


def _transition(db: Database, *, actor: str, hire_id: int, target: str, action: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        _check_transition(hire, target)
        conn.execute("UPDATE hires SET status = ? WHERE id = ?", (target, hire_id))
        db.audit(
            conn,
            actor,
            action,
            "hire",
            hire_id,
            {"reference": hire["reference"], "from": hire["status"], "to": target},
        )
        return hire_row(conn, hire_id)


def dispatch_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Reserved stock leaves the yard: the hire is now on hire."""
    return _transition(db, actor=actor, hire_id=hire_id, target="on_hire", action="hire.dispatch")


def cancel_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    return _transition(db, actor=actor, hire_id=hire_id, target="cancelled", action="hire.cancel")


def close_hire(db: Database, *, actor: str, hire_id: int) -> Row:
    """Close an off-hired hire, unless a critical defect is still open."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        _check_transition(hire, "closed")
        assert_no_open_critical_defects(conn, hire)
        conn.execute("UPDATE hires SET status = 'closed' WHERE id = ?", (hire_id,))
        db.audit(
            conn,
            actor,
            "hire.close",
            "hire",
            hire_id,
            {"reference": hire["reference"], "from": hire["status"], "to": "closed"},
        )
        return hire_row(conn, hire_id)


def get_hire(db: Database, hire_id: int) -> Row:
    with db.read() as conn:
        hire = hire_row(conn, hire_id)
        hire["lines"] = _lines(conn, hire_id)
        customer = fetch_one(
            conn, "SELECT name FROM customers WHERE id = ?", (hire["customer_id"],)
        )
        hire["customer_name"] = customer["name"] if customer else None
        hire["scaffold_tags"] = fetch_all(
            conn,
            "SELECT id, reference, label, status, current_kind, current_reason"
            " FROM scaffold_tags WHERE hire_id = ? ORDER BY id",
            (hire_id,),
        )
        hire["open_disputes"] = fetch_all(
            conn,
            "SELECT id, reference, amount_cents, status, opened_on FROM disputes"
            " WHERE hire_id = ? AND status IN ('open', 'under_review') ORDER BY id",
            (hire_id,),
        )
        hire["kit_applications"] = fetch_all(
            conn,
            "SELECT a.*, k.code AS kit_code FROM hire_kit_applications a"
            " JOIN kits k ON k.id = a.kit_id WHERE a.hire_id = ? ORDER BY a.id",
            (hire_id,),
        )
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
