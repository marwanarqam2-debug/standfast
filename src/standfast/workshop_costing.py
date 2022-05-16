"""Repair costing: parts consumed and labour logged on an order.

Parts are drawn from serviceable stock: availability must cover the
quantity (committed, damaged and lost units cannot be cannibalised),
owned stock falls by what is consumed, and shelved units are taken
off their locations greedily so located quantities keep reconciling.
Unit cost defaults to the part's replacement cost and may be
overridden with the price actually paid. Labour is minutes at an
hourly rate, costed half-up to the cent:
``(minutes * rate + 30) // 60``. The order's stored labour, parts
and total costs always reconcile.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_positive_int, require_sku
from standfast.workshop import repair_order_row


def labour_cost_cents(minutes: int, rate_cents_per_hour: int) -> int:
    """Labour cost rounded half up to the nearest cent."""
    if minutes < 0 or rate_cents_per_hour < 0:
        raise ValidationError("labour minutes and rate must not be negative", code="int_negative")
    return (minutes * rate_cents_per_hour + 30) // 60


def recompute_repair_costs(conn: sqlite3.Connection, repair_order_id: int) -> None:
    order = fetch_one(
        conn,
        "SELECT labour_minutes, labour_rate_cents_per_hour FROM repair_orders WHERE id = ?",
        (repair_order_id,),
    )
    assert order is not None
    parts_row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(amount_cents), 0) AS parts FROM repair_parts"
        " WHERE repair_order_id = ?",
        (repair_order_id,),
    )
    labour = labour_cost_cents(
        int(order["labour_minutes"]), int(order["labour_rate_cents_per_hour"])
    )
    parts = int(parts_row["parts"]) if parts_row is not None else 0
    conn.execute(
        "UPDATE repair_orders SET labour_cost_cents = ?, parts_cost_cents = ?,"
        " total_cost_cents = ? WHERE id = ?",
        (labour, parts, labour + parts, repair_order_id),
    )


def decrement_located(
    conn: sqlite3.Connection,
    db: Database,
    *,
    component_id: int,
    pool: str,
    quantity: int,
) -> list[tuple[int, int]]:
    """Take located units off shelves greedily, returning allocations.

    Locations are visited in yard-name then code order so the result
    is deterministic. Units that were never shelved simply have no
    allocation; the caller decides whether that is acceptable.
    """
    shelves = fetch_all(
        conn,
        "SELECT cl.location_id, cl.quantity FROM component_locations cl"
        " JOIN yard_locations l ON l.id = cl.location_id"
        " JOIN yards y ON y.id = l.yard_id"
        " WHERE cl.component_id = ? AND cl.condition_pool = ? AND cl.quantity > 0"
        " ORDER BY y.name, l.code",
        (component_id, pool),
    )
    allocations: list[tuple[int, int]] = []
    remaining = quantity
    for shelf in shelves:
        if remaining == 0:
            break
        taken = min(remaining, int(shelf["quantity"]))
        if taken == int(shelf["quantity"]):
            conn.execute(
                "DELETE FROM component_locations WHERE component_id = ?"
                " AND location_id = ? AND condition_pool = ?",
                (component_id, shelf["location_id"], pool),
            )
        else:
            conn.execute(
                "UPDATE component_locations SET quantity = quantity - ?, updated_at = ?"
                " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
                (taken, db.now_iso(), component_id, shelf["location_id"], pool),
            )
        allocations.append((int(shelf["location_id"]), taken))
        remaining -= taken
    return allocations


def _open_order(conn: sqlite3.Connection, repair_order_id: int, action: str) -> Row:
    order = repair_order_row(conn, repair_order_id)
    if order["status"] not in ("in_progress", "awaiting_parts"):
        raise StateError(
            f"repair order {order['reference']} is {order['status']}; start it before {action}",
            code="repair_order_transition_invalid",
        )
    return order


def add_repair_part(
    db: Database,
    *,
    actor: str,
    repair_order_id: int,
    sku: str,
    quantity: int,
    unit_cost_cents: int | None = None,
) -> Row:
    """Consume serviceable stock as a part on an open repair order."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    if unit_cost_cents is not None:
        require_non_negative_cents(unit_cost_cents, field="unit cost")
    with db.transaction() as conn:
        order = _open_order(conn, repair_order_id, "consuming parts")
        part = fetch_one(conn, "SELECT * FROM component_availability WHERE sku = ?", (clean_sku,))
        if part is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if quantity > int(part["available"]):
            raise ConflictError(
                f"only {part['available']} serviceable unit(s) of {clean_sku} are "
                f"available to consume; cannot take {quantity}",
                code="part_exceeds_available",
            )
        if unit_cost_cents is None:
            unit_cost_cents = int(part["replacement_cost_cents"])
        existing = fetch_one(
            conn,
            "SELECT * FROM repair_parts WHERE repair_order_id = ? AND component_id = ?",
            (repair_order_id, part["id"]),
        )
        if existing is not None:
            if int(existing["unit_cost_cents"]) != unit_cost_cents:
                raise ConflictError(
                    f"{clean_sku} is already on {order['reference']} at "
                    f"{existing['unit_cost_cents']} cents; cannot add at "
                    f"{unit_cost_cents} cents",
                    code="repair_part_cost_mismatch",
                )
            new_quantity = int(existing["quantity"]) + quantity
            conn.execute(
                "UPDATE repair_parts SET quantity = ?, amount_cents = ? WHERE id = ?",
                (new_quantity, new_quantity * unit_cost_cents, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO repair_parts (repair_order_id, component_id, quantity,"
                " unit_cost_cents, amount_cents, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    repair_order_id,
                    part["id"],
                    quantity,
                    unit_cost_cents,
                    quantity * unit_cost_cents,
                    db.now_iso(),
                ),
            )
        conn.execute(
            "UPDATE components SET stock_total = stock_total - ? WHERE id = ?",
            (quantity, part["id"]),
        )
        allocations = decrement_located(
            conn, db, component_id=int(part["id"]), pool="serviceable", quantity=quantity
        )
        recompute_repair_costs(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="repair_order.part_add",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "sku": clean_sku,
                "quantity": quantity,
                "unit_cost_cents": unit_cost_cents,
                "allocations": [
                    {"location_id": location_id, "quantity": taken}
                    for location_id, taken in allocations
                ],
            },
        )
        return repair_order_row(conn, repair_order_id)


def remove_repair_part(db: Database, *, actor: str, repair_order_id: int, sku: str) -> Row:
    """Return an unused part to serviceable stock, unlocated.

    The units go back into owned stock; shelving them again is a
    put-away, so reconciliation shows them unlocated until then.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        order = _open_order(conn, repair_order_id, "returning parts")
        part = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if part is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        line = fetch_one(
            conn,
            "SELECT * FROM repair_parts WHERE repair_order_id = ? AND component_id = ?",
            (repair_order_id, part["id"]),
        )
        if line is None:
            raise NotFoundError(
                f"{clean_sku} is not a part on repair order {order['reference']}",
                code="repair_part_not_found",
            )
        conn.execute("DELETE FROM repair_parts WHERE id = ?", (line["id"],))
        conn.execute(
            "UPDATE components SET stock_total = stock_total + ? WHERE id = ?",
            (line["quantity"], part["id"]),
        )
        recompute_repair_costs(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="repair_order.part_remove",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "sku": clean_sku,
                "quantity": line["quantity"],
            },
        )
        return repair_order_row(conn, repair_order_id)


def log_labour(
    db: Database,
    *,
    actor: str,
    repair_order_id: int,
    minutes: int,
    rate_cents_per_hour: int | None = None,
) -> Row:
    """Add labour minutes to an open order, optionally repricing the rate.

    A new rate reprices all minutes on the order: the rate is what
    the workshop charges for this job, not a history of rates.
    """
    actor = require_actor(actor)
    require_positive_int(minutes, field="labour minutes")
    if rate_cents_per_hour is not None:
        require_non_negative_cents(rate_cents_per_hour, field="labour rate")
    with db.transaction() as conn:
        order = _open_order(conn, repair_order_id, "logging labour")
        if rate_cents_per_hour is not None:
            conn.execute(
                "UPDATE repair_orders SET labour_rate_cents_per_hour = ? WHERE id = ?",
                (rate_cents_per_hour, repair_order_id),
            )
        conn.execute(
            "UPDATE repair_orders SET labour_minutes = labour_minutes + ? WHERE id = ?",
            (minutes, repair_order_id),
        )
        recompute_repair_costs(conn, repair_order_id)
        db.audit(
            conn,
            actor=actor,
            action="repair_order.labour",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "minutes": minutes,
                "rate_cents_per_hour": rate_cents_per_hour,
            },
        )
        return repair_order_row(conn, repair_order_id)
