"""Finishing repair orders: repaired back to stock, or scrapped.

Completion is atomic with the stock pools. Repaired units leave the
damaged pool (the same update a direct repair makes) and become
available; when the order was raised from quarantine they land
serviceable at a destination location -- the quarantine shelf by
default, or a bay the operator names -- with capacity and
reconciliation checked in the same transaction. Orders raised
without a location repair in place: shelved damaged units become
shelved serviceable units where they sit. Scrapping writes the units
off owned and damaged stock together, with a reason, and takes any
shelved damaged units off their shelves.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_non_negative_int
from standfast.workshop import repair_order_row
from standfast.workshop_costing import decrement_located, recompute_repair_costs
from standfast.yard_stock import expected_in_yards, located_quantity
from standfast.yards import check_location_capacity, require_usable_location


def _check_completed_on(order: Row, completed: date) -> None:
    if completed.isoformat() < str(order["raised_on"]):
        raise ValidationError(
            f"completed date {completed.isoformat()} is before the order was "
            f"raised ({order['raised_on']})",
            code="date_range_invalid",
        )


def _shelve_serviceable(
    conn: sqlite3.Connection,
    db: Database,
    *,
    order: Row,
    location_id: int,
    quantity: int,
) -> Row:
    """Put repaired units away serviceable, checking conservation.

    Called before the damaged pool falls, so the expected serviceable
    quantity afterwards is the current expectation plus the repaired
    quantity.
    """
    location = require_usable_location(conn, location_id)
    check_location_capacity(location, quantity)
    component = fetch_one(conn, "SELECT * FROM components WHERE id = ?", (order["component_id"],))
    assert component is not None
    located = located_quantity(conn, int(component["id"]), "serviceable")
    expected_after = expected_in_yards(conn, component, "serviceable") + quantity
    if located + quantity > expected_after:
        raise ConflictError(
            f"shelving {quantity} repaired unit(s) of {order['sku']} would locate "
            f"{located + quantity} serviceable, but only {expected_after} will be "
            "expected in yards; reconcile locations first",
            code="location_exceeds_stock",
        )
    conn.execute(
        "INSERT INTO component_locations (component_id, location_id, condition_pool,"
        " quantity, updated_at) VALUES (?, ?, 'serviceable', ?, ?)"
        " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
        " quantity = quantity + excluded.quantity, updated_at = excluded.updated_at",
        (order["component_id"], location_id, quantity, db.now_iso()),
    )
    return location


def complete_repair_order(
    db: Database,
    *,
    actor: str,
    repair_order_id: int,
    completed_on: date | None = None,
    labour_minutes: int = 0,
    to_location_id: int | None = None,
) -> Row:
    """Complete an in-progress order as repaired.

    ``labour_minutes`` adds final labour before costing. An order
    awaiting parts cannot complete -- resume it first, so the queue
    never claims a repair finished while its parts are outstanding.
    """
    actor = require_actor(actor)
    require_non_negative_int(labour_minutes, field="labour minutes")
    completed = completed_on or date.today()
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        if order["status"] != "in_progress":
            raise StateError(
                f"repair order {order['reference']} is {order['status']} and cannot "
                "be completed as repaired",
                code="repair_order_transition_invalid",
            )
        _check_completed_on(order, completed)
        component = fetch_one(
            conn, "SELECT * FROM components WHERE id = ?", (order["component_id"],)
        )
        assert component is not None
        quantity = int(order["quantity"])
        if quantity > int(component["stock_damaged"]):
            raise ConflictError(
                f"damaged pool for {order['sku']} holds {component['stock_damaged']} "
                f"unit(s), fewer than the {quantity} on {order['reference']}",
                code="repair_exceeds_damaged",
            )
        destination_id = to_location_id or order["from_location_id"]
        if destination_id is not None:
            _shelve_serviceable(
                conn, db, order=order, location_id=int(destination_id), quantity=quantity
            )
        else:
            # Repair in place: shelved damaged units become shelved
            # serviceable units at the same locations.
            allocations = decrement_located(
                conn,
                db,
                component_id=int(order["component_id"]),
                pool="damaged",
                quantity=quantity,
            )
            for location_id, taken in allocations:
                conn.execute(
                    "INSERT INTO component_locations (component_id, location_id,"
                    " condition_pool, quantity, updated_at)"
                    " VALUES (?, ?, 'serviceable', ?, ?)"
                    " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
                    " quantity = quantity + excluded.quantity,"
                    " updated_at = excluded.updated_at",
                    (order["component_id"], location_id, taken, db.now_iso()),
                )
        conn.execute(
            "UPDATE components SET stock_damaged = stock_damaged - ? WHERE id = ?",
            (quantity, order["component_id"]),
        )
        if labour_minutes:
            conn.execute(
                "UPDATE repair_orders SET labour_minutes = labour_minutes + ? WHERE id = ?",
                (labour_minutes, repair_order_id),
            )
        conn.execute(
            "UPDATE repair_orders SET status = 'completed', outcome = 'repaired',"
            " completed_on = ?, to_location_id = ? WHERE id = ?",
            (completed.isoformat(), destination_id, repair_order_id),
        )
        recompute_repair_costs(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="component.repair",
            entity_type="component",
            entity_id=int(order["component_id"]),
            detail={
                "sku": order["sku"],
                "quantity": quantity,
                "repair_order": order["reference"],
            },
        )
        finished = repair_order_row(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="repair_order.complete",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "outcome": "repaired",
                "completed_on": completed.isoformat(),
                "to_location_id": destination_id,
                "total_cost_cents": finished["total_cost_cents"],
            },
        )
        return finished


def scrap_repair_order(
    db: Database,
    *,
    actor: str,
    repair_order_id: int,
    reason: str,
    completed_on: date | None = None,
    labour_minutes: int = 0,
) -> Row:
    """Scrap the units on an open order, writing them off stock.

    Owned and damaged stock fall together by the order quantity, so
    availability is unchanged -- scrapped boards were never available
    -- and the write-off is audited with its reason. Shelved damaged
    units come off their shelves; units raised from quarantine are
    already off. Scrapping is allowed from the queue: inspection may
    condemn a board before work starts.
    """
    from standfast.validate import require_text

    actor = require_actor(actor)
    clean_reason = require_text(reason, field="scrap reason")
    require_non_negative_int(labour_minutes, field="labour minutes")
    completed = completed_on or date.today()
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        if order["status"] not in ("queued", "in_progress", "awaiting_parts"):
            raise StateError(
                f"repair order {order['reference']} is {order['status']} and cannot be scrapped",
                code="repair_order_transition_invalid",
            )
        _check_completed_on(order, completed)
        component = fetch_one(
            conn, "SELECT * FROM components WHERE id = ?", (order["component_id"],)
        )
        assert component is not None
        quantity = int(order["quantity"])
        if quantity > int(component["stock_damaged"]) or quantity > int(component["stock_total"]):
            raise ConflictError(
                f"stock pools for {order['sku']} cannot write off {quantity} unit(s): "
                f"{component['stock_total']} owned, {component['stock_damaged']} damaged",
                code="repair_exceeds_damaged",
            )
        if order["from_location_id"] is None:
            decrement_located(
                conn,
                db,
                component_id=int(order["component_id"]),
                pool="damaged",
                quantity=quantity,
            )
        conn.execute(
            "UPDATE components SET stock_total = stock_total - ?,"
            " stock_damaged = stock_damaged - ? WHERE id = ?",
            (quantity, quantity, order["component_id"]),
        )
        if labour_minutes:
            conn.execute(
                "UPDATE repair_orders SET labour_minutes = labour_minutes + ? WHERE id = ?",
                (labour_minutes, repair_order_id),
            )
        conn.execute(
            "UPDATE repair_orders SET status = 'scrapped', outcome = 'scrapped',"
            " completed_on = ?, scrap_reason = ? WHERE id = ?",
            (completed.isoformat(), clean_reason, repair_order_id),
        )
        recompute_repair_costs(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="component.stock_adjust",
            entity_type="component",
            entity_id=int(order["component_id"]),
            detail={
                "sku": order["sku"],
                "delta": -quantity,
                "reason": f"scrapped on {order['reference']}: {clean_reason}",
            },
        )
        finished = repair_order_row(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="repair_order.scrap",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "outcome": "scrapped",
                "reason": clean_reason,
                "completed_on": completed.isoformat(),
                "total_cost_cents": finished["total_cost_cents"],
            },
        )
        return finished
