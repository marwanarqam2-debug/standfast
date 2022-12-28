"""Yard-to-yard transfer orders and the in-transit pool.

A transfer order is planned in ``draft`` (reserving nothing), then
``dispatched``: units are picked from named source locations in the
origin yard and enter the in-transit pool -- located at neither yard,
subtracted from what the reconciliation rule expects yards to hold
(see :mod:`standfast.yard_stock`). Receiving shelves units at a
destination location in the target yard, in as many part-receipts as
the truck makes. Units that never arrive are declared as variance
with a reason: they are written into the lost pool (and out of the
damaged pool, for damaged stock), so conservation holds exactly --
dispatched = received + variance + still in transit, always.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from standfast.components import component_row, stored_quantity
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)
from standfast.yard_stock import CONDITION_POOLS, _decrement, _source_location
from standfast.yards import check_location_capacity, require_active_yard, require_usable_location

TRANSFER_STATUSES = ("draft", "dispatched", "part_received", "received", "cancelled")

_ORDER_SELECT = (
    "SELECT o.*, fy.name AS from_yard_name, ty.name AS to_yard_name"
    " FROM transfer_orders o"
    " JOIN yards fy ON fy.id = o.from_yard_id"
    " JOIN yards ty ON ty.id = o.to_yard_id"
)


def _order_row(conn: sqlite3.Connection, order_id: int) -> Row:
    row = fetch_one(conn, _ORDER_SELECT + " WHERE o.id = ?", (order_id,))
    if row is None:
        raise NotFoundError(f"transfer order {order_id} does not exist", code="transfer_not_found")
    row["lines"] = fetch_all(
        conn,
        "SELECT l.*, c.sku, c.name AS component_name,"
        " loc.code AS source_location_code,"
        " l.quantity - l.received_quantity - l.variance_quantity AS in_transit"
        " FROM transfer_order_lines l"
        " JOIN components c ON c.id = l.component_id"
        " JOIN yard_locations loc ON loc.id = l.source_location_id"
        " WHERE l.transfer_order_id = ? ORDER BY c.sku, l.id",
        (order_id,),
    )
    row["total_quantity"] = sum(int(line["quantity"]) for line in row["lines"])
    row["total_received"] = sum(int(line["received_quantity"]) for line in row["lines"])
    row["total_variance"] = sum(int(line["variance_quantity"]) for line in row["lines"])
    row["total_in_transit"] = sum(int(line["in_transit"]) for line in row["lines"])
    return row


def create_transfer(
    db: Database,
    *,
    actor: str,
    from_yard_id: int,
    to_yard_id: int,
    lines: Sequence[tuple[str, int, int, str]],
    notes: str | None = None,
) -> Row:
    """Plan a transfer. ``lines`` are (sku, source_location_id, qty, pool).

    Draft orders reserve nothing; stock is checked and picked at
    dispatch, so a plan can be made before the stock is shelved.
    """
    actor = require_actor(actor)
    if from_yard_id == to_yard_id:
        raise ValidationError(
            "a transfer's origin and destination yards must differ",
            code="transfer_yards_same",
        )
    if not lines:
        raise ValidationError("a transfer needs at least one line", code="transfer_no_lines")
    clean_lines = []
    for sku, location_id, quantity, pool in lines:
        require_positive_int(quantity, field="quantity")
        clean_lines.append(
            (
                require_sku(sku),
                location_id,
                quantity,
                require_choice(pool, CONDITION_POOLS, field="condition pool"),
            )
        )
    with db.transaction() as conn:
        require_active_yard(conn, from_yard_id)
        require_active_yard(conn, to_yard_id)
        resolved = []
        for sku, location_id, quantity, pool in clean_lines:
            component = component_row(conn, sku)
            location = _source_location(conn, location_id)
            if int(location["yard_id"]) != from_yard_id:
                raise ValidationError(
                    f"location {location['code']} is in yard {location['yard_name']!r},"
                    " not the transfer's origin yard",
                    code="transfer_source_yard_mismatch",
                )
            resolved.append((component, location, quantity, pool))
        cursor = conn.execute(
            "INSERT INTO transfer_orders (reference, from_yard_id, to_yard_id, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?)",
            (from_yard_id, to_yard_id, optional_text(notes, field="notes"), actor, db.now_iso()),
        )
        order_id = int(cursor.lastrowid or 0)
        reference = f"TRF-{order_id:06d}"
        conn.execute("UPDATE transfer_orders SET reference = ? WHERE id = ?", (reference, order_id))
        for component, location, quantity, pool in resolved:
            conn.execute(
                "INSERT INTO transfer_order_lines (transfer_order_id, component_id,"
                " source_location_id, condition_pool, quantity)"
                " VALUES (?, ?, ?, ?, ?)",
                (order_id, component["id"], location["id"], pool, quantity),
            )
        db.audit(
            conn,
            actor=actor,
            action="transfer.create",
            entity_type="transfer_order",
            entity_id=order_id,
            detail={
                "reference": reference,
                "from_yard_id": from_yard_id,
                "to_yard_id": to_yard_id,
                "lines": len(resolved),
            },
        )
        return _order_row(conn, order_id)


def get_transfer(db: Database, order_id: int) -> Row:
    with db.read() as conn:
        return _order_row(conn, order_id)


def list_transfers(
    db: Database,
    *,
    status: str | None = None,
    from_yard_id: int | None = None,
    to_yard_id: int | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, TRANSFER_STATUSES, field="transfer status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT id FROM transfer_orders"
            " WHERE (? IS NULL OR status = ?)"
            " AND (? IS NULL OR from_yard_id = ?)"
            " AND (? IS NULL OR to_yard_id = ?)"
            " ORDER BY created_at, id",
            (status, status, from_yard_id, from_yard_id, to_yard_id, to_yard_id),
        )
        return [_order_row(conn, int(row["id"])) for row in rows]


def dispatch_transfer(db: Database, *, actor: str, order_id: int) -> Row:
    """Pick every line from its source location into the in-transit pool.

    All-or-nothing: if any source shelf is short, nothing moves.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] != "draft":
            raise StateError(
                f"transfer {order['reference']} is {order['status']}; only draft"
                " orders can be dispatched",
                code="transfer_transition_invalid",
            )
        require_active_yard(conn, int(order["from_yard_id"]))
        require_active_yard(conn, int(order["to_yard_id"]))
        # Aggregate demand per shelf first, so two lines drawing on one
        # shelf are checked against their combined quantity.
        demand: dict[tuple[int, int, str], int] = {}
        for line in order["lines"]:
            key = (
                int(line["component_id"]),
                int(line["source_location_id"]),
                str(line["condition_pool"]),
            )
            demand[key] = demand.get(key, 0) + int(line["quantity"])
        for (component_id, location_id, pool), quantity in demand.items():
            location = _source_location(conn, location_id)
            stored = stored_quantity(
                conn, component_id=component_id, location_id=location_id, pool=pool
            )
            if quantity > stored:
                sku = next(
                    str(line["sku"])
                    for line in order["lines"]
                    if int(line["component_id"]) == component_id
                )
                raise ConflictError(
                    f"location {location['code']} holds {stored} {pool} unit(s)"
                    f" of {sku}; transfer {order['reference']} needs {quantity}",
                    code="transfer_source_insufficient",
                )
        for line in order["lines"]:
            _decrement(
                conn,
                db,
                component_id=int(line["component_id"]),
                location_id=int(line["source_location_id"]),
                pool=str(line["condition_pool"]),
                quantity=int(line["quantity"]),
                sku=str(line["sku"]),
                location_code=str(line["source_location_code"]),
            )
        conn.execute(
            "UPDATE transfer_orders SET status = 'dispatched', dispatched_by = ?,"
            " dispatched_at = ? WHERE id = ?",
            (actor, db.now_iso(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="transfer.dispatch",
            entity_type="transfer_order",
            entity_id=order_id,
            detail={
                "reference": order["reference"],
                "total_quantity": order["total_quantity"],
            },
        )
        return _order_row(conn, order_id)


def _refresh_status(conn: sqlite3.Connection, db: Database, actor: str, order: Row) -> Row:
    refreshed = _order_row(conn, int(order["id"]))
    if int(refreshed["total_in_transit"]) == 0:
        conn.execute(
            "UPDATE transfer_orders SET status = 'received', received_by = ?,"
            " received_at = ? WHERE id = ?",
            (actor, db.now_iso(), order["id"]),
        )
    elif int(refreshed["total_received"]) + int(refreshed["total_variance"]) > 0:
        conn.execute(
            "UPDATE transfer_orders SET status = 'part_received' WHERE id = ?",
            (order["id"],),
        )
    return _order_row(conn, int(order["id"]))


def _live_line(conn: sqlite3.Connection, order_id: int, line_id: int) -> tuple[Row, Row]:
    order = _order_row(conn, order_id)
    if order["status"] not in ("dispatched", "part_received"):
        raise StateError(
            f"transfer {order['reference']} is {order['status']}; stock can only"
            " be received or written off while dispatched or part-received",
            code="transfer_transition_invalid",
        )
    for line in order["lines"]:
        if int(line["id"]) == line_id:
            return order, line
    raise NotFoundError(
        f"line {line_id} does not exist on transfer {order['reference']}",
        code="transfer_line_not_found",
    )


def receive_transfer(
    db: Database,
    *,
    actor: str,
    order_id: int,
    line_id: int,
    location_id: int,
    quantity: int,
) -> Row:
    """Shelve received units at a destination-yard location."""
    actor = require_actor(actor)
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        order, line = _live_line(conn, order_id, line_id)
        if quantity > int(line["in_transit"]):
            raise ConflictError(
                f"line {line_id} ({line['sku']}) has {line['in_transit']} unit(s)"
                f" in transit; cannot receive {quantity}",
                code="transfer_over_receipt",
            )
        location = require_usable_location(conn, location_id)
        if int(location["yard_id"]) != int(order["to_yard_id"]):
            raise ValidationError(
                f"location {location['code']} is in yard {location['yard_name']!r},"
                " not the transfer's destination yard",
                code="transfer_destination_yard_mismatch",
            )
        check_location_capacity(location, quantity)
        conn.execute(
            "INSERT INTO component_locations (component_id, location_id, condition_pool,"
            " quantity, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
            " quantity = quantity + excluded.quantity, updated_at = excluded.updated_at",
            (line["component_id"], location_id, line["condition_pool"], quantity, db.now_iso()),
        )
        conn.execute(
            "UPDATE transfer_order_lines SET received_quantity = received_quantity + ?"
            " WHERE id = ?",
            (quantity, line_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="transfer.receive",
            entity_type="transfer_order",
            entity_id=order_id,
            detail={
                "reference": order["reference"],
                "sku": line["sku"],
                "pool": line["condition_pool"],
                "quantity": quantity,
                "location_code": location["code"],
            },
        )
        return _refresh_status(conn, db, actor, order)


def declare_transfer_variance(
    db: Database,
    *,
    actor: str,
    order_id: int,
    line_id: int,
    quantity: int,
    reason: str,
) -> Row:
    """Write off in-transit units that will never arrive, with a reason.

    The units enter the lost pool (leaving the damaged pool first for
    damaged stock), keeping dispatched = received + variance +
    in-transit and the reconciliation rule exact.
    """
    actor = require_actor(actor)
    require_positive_int(quantity, field="quantity")
    clean_reason = require_text(reason, field="variance reason")
    with db.transaction() as conn:
        order, line = _live_line(conn, order_id, line_id)
        if quantity > int(line["in_transit"]):
            raise ConflictError(
                f"line {line_id} ({line['sku']}) has {line['in_transit']} unit(s)"
                f" in transit; cannot write off {quantity}",
                code="transfer_variance_exceeds_transit",
            )
        if line["condition_pool"] == "damaged":
            conn.execute(
                "UPDATE components SET stock_damaged = stock_damaged - ?,"
                " stock_lost = stock_lost + ? WHERE id = ?",
                (quantity, quantity, line["component_id"]),
            )
        else:
            conn.execute(
                "UPDATE components SET stock_lost = stock_lost + ? WHERE id = ?",
                (quantity, line["component_id"]),
            )
        conn.execute(
            "UPDATE transfer_order_lines SET variance_quantity = variance_quantity + ?,"
            " variance_reason = ? WHERE id = ?",
            (quantity, clean_reason, line_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="transfer.variance",
            entity_type="transfer_order",
            entity_id=order_id,
            detail={
                "reference": order["reference"],
                "sku": line["sku"],
                "pool": line["condition_pool"],
                "quantity": quantity,
                "reason": clean_reason,
            },
        )
        return _refresh_status(conn, db, actor, order)


def cancel_transfer(db: Database, *, actor: str, order_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancellation reason")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] != "draft":
            raise StateError(
                f"transfer {order['reference']} is {order['status']}; only draft"
                " orders can be cancelled (dispatched stock must be received"
                " or declared variance)",
                code="transfer_transition_invalid",
            )
        conn.execute(
            "UPDATE transfer_orders SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="transfer.cancel",
            entity_type="transfer_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "reason": clean_reason},
        )
        return _order_row(conn, order_id)
