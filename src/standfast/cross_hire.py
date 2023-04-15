"""Cross-hire: kit hired in from other firms to cover shortages.

Borrowed units never enter the owned pools -- ``stock_total``,
damaged and lost are untouched by every operation here. They join
availability through the view's ``cross_hired`` column while
received and not yet returned or written off, so a hire can be
reserved against them and the owned shortfall stays visible as
``owned_available``.

Returning units to their owner is capped at the borrowed units
not needed to cover committed hires: you cannot send back kit
that is out on a customer's scaffold.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.billing import chargeable_weeks
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_positive_int,
    require_sku,
    require_text,
)

CROSS_HIRE_STATUSES = (
    "ordered",
    "part_received",
    "received",
    "part_returned",
    "returned",
    "cancelled",
)


def _status_for(row: Row) -> str:
    received = int(row["received_quantity"])
    gone = int(row["returned_quantity"]) + int(row["written_off_quantity"])
    if received == 0:
        return "ordered"
    if gone == received and received == int(row["quantity"]):
        return "returned"
    if gone > 0:
        return "part_returned"
    if received < int(row["quantity"]):
        return "part_received"
    return "received"


def _decorate(row: Row, as_of: date) -> Row:
    received = int(row["received_quantity"])
    gone = int(row["returned_quantity"]) + int(row["written_off_quantity"])
    row["on_hand_quantity"] = received - gone
    row["outstanding_quantity"] = int(row["quantity"]) - received
    weeks = chargeable_weeks(
        date.fromisoformat(str(row["period_from"])),
        date.fromisoformat(str(row["period_to"])),
    )
    row["chargeable_weeks"] = weeks
    row["period_cost_cents"] = received * int(row["weekly_rate_cents"]) * weeks
    row["overdue"] = (
        row["status"] not in ("returned", "cancelled")
        and as_of.isoformat() > str(row["period_to"])
        and row["on_hand_quantity"] > 0
    )
    row["days_overdue"] = (
        (as_of - date.fromisoformat(str(row["period_to"]))).days if row["overdue"] else 0
    )
    return row


def _order_row(conn: sqlite3.Connection, order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT x.*, c.sku, c.name AS component_name,"
        " c.replacement_cost_cents, h.reference AS hire_reference"
        " FROM cross_hire_orders x"
        " JOIN components c ON c.id = x.component_id"
        " LEFT JOIN hires h ON h.id = x.hire_id WHERE x.id = ?",
        (order_id,),
    )
    if row is None:
        raise NotFoundError(
            f"cross-hire order {order_id} does not exist", code="cross_hire_not_found"
        )
    return row


def create_cross_hire(
    db: Database,
    *,
    actor: str,
    supplier_name: str,
    sku: str,
    quantity: int,
    weekly_rate_cents: int,
    period_from: date,
    period_to: date,
    supplier_reference: str | None = None,
    hire_id: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_supplier = require_text(supplier_name, field="supplier name")
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    require_non_negative_cents(weekly_rate_cents, field="weekly rate")
    require_date_range(period_from, period_to, start_field="period from", end_field="period to")
    with db.transaction() as conn:
        component = fetch_one(conn, "SELECT id, status FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if component["status"] != "active":
            raise StateError(
                f"component {clean_sku} is retired; cross-hire needs an active component",
                code="component_retired",
            )
        if (
            hire_id is not None
            and fetch_one(conn, "SELECT id FROM hires WHERE id = ?", (hire_id,)) is None
        ):
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        cursor = conn.execute(
            "INSERT INTO cross_hire_orders (reference, supplier_name, supplier_reference,"
            " component_id, quantity, weekly_rate_cents, hire_id, period_from, period_to,"
            " notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_supplier,
                optional_text(supplier_reference, field="supplier reference", max_length=100),
                int(component["id"]),
                quantity,
                weekly_rate_cents,
                hire_id,
                period_from.isoformat(),
                period_to.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        order_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "cross_hire_orders", order_id, "XHO")
        db.audit(
            conn,
            actor=actor,
            action="cross_hire.create",
            entity_type="cross_hire_order",
            entity_id=order_id,
            detail={
                "reference": reference,
                "supplier_name": clean_supplier,
                "sku": clean_sku,
                "quantity": quantity,
            },
        )
        return _decorate(_order_row(conn, order_id), date.today())


def get_cross_hire(db: Database, order_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _decorate(_order_row(conn, order_id), as_of or date.today())


def list_cross_hire(
    db: Database,
    *,
    status: str | None = None,
    sku: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("x.status = ?")
        params.append(require_choice(status, CROSS_HIRE_STATUSES, field="status"))
    if sku is not None:
        clauses.append("c.sku = ?")
        params.append(require_sku(sku))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT x.*, c.sku, c.name AS component_name, c.replacement_cost_cents,"  # noqa: S608
            " h.reference AS hire_reference FROM cross_hire_orders x"
            " JOIN components c ON c.id = x.component_id"
            f" LEFT JOIN hires h ON h.id = x.hire_id{where}"
            " ORDER BY x.period_to, x.id",
            tuple(params),
        )
    return [_decorate(row, as_of or date.today()) for row in rows]


def receive_cross_hire(
    db: Database, *, actor: str, order_id: int, quantity: int, received_on: date
) -> Row:
    actor = require_actor(actor)
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] in ("returned", "cancelled"):
            raise StateError(
                f"{order['reference']} is {order['status']}; nothing more can arrive",
                code="cross_hire_state_invalid",
            )
        outstanding = int(order["quantity"]) - int(order["received_quantity"])
        if quantity > outstanding:
            raise ValidationError(
                f"receiving {quantity} exceeds the {outstanding} still outstanding"
                f" on {order['reference']}",
                code="cross_hire_over_receipt",
            )
        order["received_quantity"] = int(order["received_quantity"]) + quantity
        conn.execute(
            "UPDATE cross_hire_orders SET received_quantity = ?, status = ?,"
            " received_on = COALESCE(received_on, ?) WHERE id = ?",
            (
                order["received_quantity"],
                _status_for(order),
                received_on.isoformat(),
                order_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="cross_hire.receive",
            entity_type="cross_hire_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "quantity": quantity},
        )
        return _decorate(_order_row(conn, order_id), date.today())


def return_cross_hire(
    db: Database,
    *,
    actor: str,
    order_id: int,
    quantity: int,
    returned_on: date,
    written_off_quantity: int = 0,
) -> Row:
    """Return units to the owner; written-off units are damaged/lost
    while with us and stay payable at replacement cost."""
    actor = require_actor(actor)
    require_positive_int(quantity + written_off_quantity, field="quantity")
    if quantity < 0 or written_off_quantity < 0:
        raise ValidationError("quantities cannot be negative", code="quantity_negative")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] in ("ordered", "returned", "cancelled"):
            raise StateError(
                f"{order['reference']} is {order['status']}; nothing to return",
                code="cross_hire_state_invalid",
            )
        on_hand = (
            int(order["received_quantity"])
            - int(order["returned_quantity"])
            - int(order["written_off_quantity"])
        )
        total = quantity + written_off_quantity
        if total > on_hand:
            raise ValidationError(
                f"returning {total} exceeds the {on_hand} borrowed units on hand"
                f" on {order['reference']}",
                code="cross_hire_over_return",
            )
        if quantity > 0:
            availability = fetch_one(
                conn,
                "SELECT available, cross_hired FROM component_availability WHERE id = ?",
                (int(order["component_id"]),),
            )
            returnable = min(
                on_hand,
                int(availability["available"]) if availability else 0,
            )
            if quantity > returnable:
                raise StateError(
                    f"only {returnable} borrowed unit(s) can go back now; the rest"
                    " are needed to cover committed hires",
                    code="cross_hire_committed",
                )
        order["returned_quantity"] = int(order["returned_quantity"]) + quantity
        order["written_off_quantity"] = int(order["written_off_quantity"]) + written_off_quantity
        status = _status_for(order)
        # An order short-received and fully returned closes as returned
        # only when nothing is outstanding; otherwise it stays part_returned
        # until cancelled or the balance arrives.
        conn.execute(
            "UPDATE cross_hire_orders SET returned_quantity = ?,"
            " written_off_quantity = ?, status = ?, returned_on = ? WHERE id = ?",
            (
                order["returned_quantity"],
                order["written_off_quantity"],
                status,
                returned_on.isoformat(),
                order_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="cross_hire.return",
            entity_type="cross_hire_order",
            entity_id=order_id,
            detail={
                "reference": order["reference"],
                "quantity": quantity,
                "written_off_quantity": written_off_quantity,
            },
        )
        return _decorate(_order_row(conn, order_id), date.today())


def cancel_cross_hire(db: Database, *, actor: str, order_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        on_hand = (
            int(order["received_quantity"])
            - int(order["returned_quantity"])
            - int(order["written_off_quantity"])
        )
        if order["status"] in ("returned", "cancelled") or on_hand > 0:
            raise StateError(
                f"{order['reference']} is {order['status']} with {on_hand} unit(s)"
                " on hand; return borrowed kit before cancelling",
                code="cross_hire_state_invalid",
            )
        conn.execute(
            "UPDATE cross_hire_orders SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="cross_hire.cancel",
            entity_type="cross_hire_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "reason": clean_reason},
        )
        return _decorate(_order_row(conn, order_id), date.today())


def extend_cross_hire(
    db: Database, *, actor: str, order_id: int, new_period_to: date, reason: str
) -> Row:
    """Extend the agreed period with the owning firm.

    Forward only, with a reason: the period drives cost and overdue
    state, so shortening it would rewrite what was already owed.
    Terminal orders cannot be extended -- a fresh order is the
    honest record. Extending re-arms the overdue ops reminder,
    whose dedupe key carries the period end.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="extension reason")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] in ("returned", "cancelled"):
            raise StateError(
                f"{order['reference']} is {order['status']} and cannot be extended",
                code="cross_hire_state_invalid",
            )
        if new_period_to.isoformat() <= str(order["period_to"]):
            raise ValidationError(
                f"new period end {new_period_to.isoformat()} must be after the"
                f" current period end {order['period_to']}",
                code="cross_hire_extension_invalid",
            )
        conn.execute(
            "UPDATE cross_hire_orders SET period_to = ? WHERE id = ?",
            (new_period_to.isoformat(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="cross_hire.extend",
            entity_type="cross_hire_order",
            entity_id=order_id,
            detail={
                "reference": order["reference"],
                "old_period_to": order["period_to"],
                "new_period_to": new_period_to.isoformat(),
                "reason": clean_reason,
            },
        )
        return _decorate(_order_row(conn, order_id), date.today())
