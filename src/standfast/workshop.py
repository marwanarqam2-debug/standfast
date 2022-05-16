"""Workshop repair orders: damaged stock back to serviceable, or scrap.

A repair order claims a quantity of one component from the damaged
pool. The pool itself does not move while the order is open -- the
units are still damaged, just spoken for -- so open orders allocate
against the pool and the same damaged board cannot be promised to
two repairs, or repaired directly behind the workshop's back.
Completing an order returns the units to serviceable through the
same pool update as a direct repair; scrapping writes them off owned
stock with a reason. Parts consumed and labour logged are costed in
integer cents on the order, so repair-versus-replace is a query, not
an opinion.

Units may be raised from a quarantine location: they leave the shelf
(located damaged falls, the pool does not) and, on completion, land
serviceable at a destination location. Without locations the pools
still conserve exactly and located drift is reported by the yard
reconciliation, as everywhere else.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)

REPAIR_SOURCES = ("hire", "inspection", "stock")
REPAIR_PRIORITIES = ("low", "normal", "high", "urgent")
REPAIR_STATUSES = (
    "queued",
    "in_progress",
    "awaiting_parts",
    "completed",
    "scrapped",
    "cancelled",
)
OPEN_REPAIR_STATUSES = ("queued", "in_progress", "awaiting_parts")
PRIORITY_RANK = {"urgent": 0, "high": 1, "normal": 2, "low": 3}


def repair_order_row(conn: sqlite3.Connection, repair_order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT ro.*, c.sku, c.name AS component_name,"
        " c.replacement_cost_cents, h.reference AS source_hire_reference,"
        " fl.code AS from_location_code, tl.code AS to_location_code"
        " FROM repair_orders ro"
        " JOIN components c ON c.id = ro.component_id"
        " LEFT JOIN hires h ON h.id = ro.source_hire_id"
        " LEFT JOIN yard_locations fl ON fl.id = ro.from_location_id"
        " LEFT JOIN yard_locations tl ON tl.id = ro.to_location_id"
        " WHERE ro.id = ?",
        (repair_order_id,),
    )
    if row is None:
        raise NotFoundError(
            f"repair order {repair_order_id} does not exist", code="repair_order_not_found"
        )
    row["parts"] = fetch_all(
        conn,
        "SELECT rp.*, c.sku, c.name AS component_name FROM repair_parts rp"
        " JOIN components c ON c.id = rp.component_id"
        " WHERE rp.repair_order_id = ? ORDER BY c.sku",
        (repair_order_id,),
    )
    return row


def open_repair_quantity(
    conn: sqlite3.Connection, component_id: int, *, exclude_order_id: int | None = None
) -> int:
    """Damaged units of a component already claimed by open orders."""
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(quantity), 0) AS claimed FROM repair_orders"
        " WHERE component_id = ? AND status IN ('queued', 'in_progress', 'awaiting_parts')"
        " AND (? IS NULL OR id != ?)",
        (component_id, exclude_order_id, exclude_order_id),
    )
    return int(row["claimed"]) if row is not None else 0


def _component(conn: sqlite3.Connection, sku: str) -> Row:
    row = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (sku,))
    if row is None:
        raise NotFoundError(f"component {sku} does not exist", code="component_not_found")
    return row


def _take_from_quarantine(
    conn: sqlite3.Connection, db: Database, *, component: Row, location_id: int, quantity: int
) -> Row:
    """Move damaged units off a quarantine shelf into the workshop."""
    location = fetch_one(
        conn,
        "SELECT l.*, y.name AS yard_name, y.status AS yard_status FROM yard_locations l"
        " JOIN yards y ON y.id = l.yard_id WHERE l.id = ?",
        (location_id,),
    )
    if location is None:
        raise NotFoundError(f"location {location_id} does not exist", code="location_not_found")
    if location["yard_status"] != "active":
        raise ConflictError(f"yard {location['yard_name']!r} is closed", code="yard_closed")
    if location["kind"] != "quarantine":
        raise ValidationError(
            f"location {location['code']} is a {location['kind']}, not quarantine; "
            "damaged units are raised from quarantine",
            code="repair_location_not_quarantine",
        )
    stored_row = fetch_one(
        conn,
        "SELECT quantity FROM component_locations WHERE component_id = ?"
        " AND location_id = ? AND condition_pool = 'damaged'",
        (component["id"], location_id),
    )
    stored = int(stored_row["quantity"]) if stored_row is not None else 0
    if quantity > stored:
        raise ConflictError(
            f"quarantine {location['code']} holds {stored} damaged unit(s) of "
            f"{component['sku']}; cannot raise a repair for {quantity}",
            code="location_insufficient_stock",
        )
    if quantity == stored:
        conn.execute(
            "DELETE FROM component_locations WHERE component_id = ? AND location_id = ?"
            " AND condition_pool = 'damaged'",
            (component["id"], location_id),
        )
    else:
        conn.execute(
            "UPDATE component_locations SET quantity = quantity - ?, updated_at = ?"
            " WHERE component_id = ? AND location_id = ? AND condition_pool = 'damaged'",
            (quantity, db.now_iso(), component["id"], location_id),
        )
    return location


def raise_repair_order(
    db: Database,
    *,
    actor: str,
    sku: str,
    quantity: int,
    fault_description: str,
    source: str = "stock",
    source_hire_id: int | None = None,
    source_inspection_id: int | None = None,
    priority: str = "normal",
    labour_rate_cents_per_hour: int = 0,
    from_location_id: int | None = None,
    raised_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Raise a repair order against the damaged pool.

    The quantity must fit the unclaimed damaged pool: damaged units
    minus what open orders already claim. Source provenance is
    checked -- a hire source needs that hire and the component on it,
    an inspection source needs that inspection, and stock needs
    neither.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    clean_fault = require_text(fault_description, field="fault description", max_length=500)
    clean_source = require_choice(source, REPAIR_SOURCES, field="repair source")
    clean_priority = require_choice(priority, REPAIR_PRIORITIES, field="priority")
    require_non_negative_cents(labour_rate_cents_per_hour, field="labour rate")
    if clean_source == "hire" and source_hire_id is None:
        raise ValidationError(
            "a hire-sourced repair needs --hire-id", code="repair_source_id_required"
        )
    if clean_source == "inspection" and source_inspection_id is None:
        raise ValidationError(
            "an inspection-sourced repair needs --inspection-id",
            code="repair_source_id_required",
        )
    if clean_source != "hire" and source_hire_id is not None:
        raise ValidationError(
            "only a hire-sourced repair may name a hire", code="repair_source_mismatch"
        )
    if clean_source != "inspection" and source_inspection_id is not None:
        raise ValidationError(
            "only an inspection-sourced repair may name an inspection",
            code="repair_source_mismatch",
        )
    raised = raised_on or date.today()
    with db.transaction() as conn:
        component = _component(conn, clean_sku)
        if source_hire_id is not None:
            hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (source_hire_id,))
            if hire is None:
                raise NotFoundError(f"hire {source_hire_id} does not exist", code="hire_not_found")
            line = fetch_one(
                conn,
                "SELECT id FROM hire_lines WHERE hire_id = ? AND component_id = ?",
                (source_hire_id, component["id"]),
            )
            if line is None:
                raise ValidationError(
                    f"{clean_sku} is not on hire {hire['reference']}",
                    code="repair_component_not_on_hire",
                )
        if source_inspection_id is not None:
            inspection = fetch_one(
                conn, "SELECT id FROM inspections WHERE id = ?", (source_inspection_id,)
            )
            if inspection is None:
                raise NotFoundError(
                    f"inspection {source_inspection_id} does not exist",
                    code="inspection_not_found",
                )
        claimed = open_repair_quantity(conn, int(component["id"]))
        unclaimed = int(component["stock_damaged"]) - claimed
        if quantity > unclaimed:
            raise ConflictError(
                f"only {unclaimed} damaged unit(s) of {clean_sku} are unclaimed "
                f"({component['stock_damaged']} damaged, {claimed} already in "
                f"open repair orders); cannot raise a repair for {quantity}",
                code="repair_exceeds_damaged",
            )
        location = None
        if from_location_id is not None:
            location = _take_from_quarantine(
                conn, db, component=component, location_id=from_location_id, quantity=quantity
            )
        cursor = conn.execute(
            "INSERT INTO repair_orders (reference, component_id, quantity, source,"
            " source_hire_id, source_inspection_id, from_location_id, priority,"
            " fault_description, labour_rate_cents_per_hour, notes, raised_on,"
            " created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                component["id"],
                quantity,
                clean_source,
                source_hire_id,
                source_inspection_id,
                from_location_id,
                clean_priority,
                clean_fault,
                labour_rate_cents_per_hour,
                optional_text(notes, field="notes"),
                raised.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        order_id = int(cursor.lastrowid or 0)
        reference = f"RO-{order_id:06d}"
        conn.execute("UPDATE repair_orders SET reference = ? WHERE id = ?", (reference, order_id))
        db.audit(
            conn,
            actor=actor,
            action="repair_order.raise",
            entity_type="repair_order",
            entity_id=order_id,
            detail={
                "reference": reference,
                "sku": clean_sku,
                "quantity": quantity,
                "source": clean_source,
                "priority": clean_priority,
                "from_location_id": from_location_id,
                "from_location_code": location["code"] if location else None,
            },
        )
        return repair_order_row(conn, order_id)


def get_repair_order(db: Database, repair_order_id: int) -> Row:
    with db.read() as conn:
        return repair_order_row(conn, repair_order_id)


def list_repair_orders(
    db: Database, *, status: str | None = None, sku: str | None = None
) -> list[Row]:
    if status is not None:
        status = require_choice(status, REPAIR_STATUSES, field="repair status")
    with db.read() as conn:
        component_id: int | None = None
        if sku is not None:
            component_id = int(_component(conn, require_sku(sku))["id"])
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku, c.name AS component_name FROM repair_orders ro"
            " JOIN components c ON c.id = ro.component_id"
            " WHERE (? IS NULL OR ro.status = ?) AND (? IS NULL OR ro.component_id = ?)"
            " ORDER BY ro.raised_on, ro.id",
            (status, status, component_id, component_id),
        )
    return rows


def _transition(order: Row, allowed: tuple[str, ...], action: str) -> None:
    if order["status"] not in allowed:
        raise StateError(
            f"repair order {order['reference']} is {order['status']} and cannot {action}",
            code="repair_order_transition_invalid",
        )


def start_repair_order(
    db: Database, *, actor: str, repair_order_id: int, started_on: date | None = None
) -> Row:
    actor = require_actor(actor)
    started = started_on or date.today()
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        _transition(order, ("queued",), "be started")
        if started.isoformat() < str(order["raised_on"]):
            raise ValidationError(
                f"started date {started.isoformat()} is before the order was "
                f"raised ({order['raised_on']})",
                code="date_range_invalid",
            )
        conn.execute(
            "UPDATE repair_orders SET status = 'in_progress', started_on = ? WHERE id = ?",
            (started.isoformat(), repair_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="repair_order.start",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={"reference": order["reference"], "started_on": started.isoformat()},
        )
        return repair_order_row(conn, repair_order_id)


def await_parts(db: Database, *, actor: str, repair_order_id: int) -> Row:
    """Park an in-progress order while parts are sourced."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        _transition(order, ("in_progress",), "await parts")
        conn.execute(
            "UPDATE repair_orders SET status = 'awaiting_parts' WHERE id = ?",
            (repair_order_id,),
        )
        db.audit(
            conn,
            actor=actor,
            action="repair_order.await_parts",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={"reference": order["reference"]},
        )
        return repair_order_row(conn, repair_order_id)


def resume_repair_order(db: Database, *, actor: str, repair_order_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        _transition(order, ("awaiting_parts",), "be resumed")
        conn.execute(
            "UPDATE repair_orders SET status = 'in_progress' WHERE id = ?",
            (repair_order_id,),
        )
        db.audit(
            conn,
            actor=actor,
            action="repair_order.resume",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={"reference": order["reference"]},
        )
        return repair_order_row(conn, repair_order_id)


def reprioritise_repair_order(
    db: Database, *, actor: str, repair_order_id: int, priority: str
) -> Row:
    actor = require_actor(actor)
    clean_priority = require_choice(priority, REPAIR_PRIORITIES, field="priority")
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        _transition(order, OPEN_REPAIR_STATUSES, "be reprioritised")
        conn.execute(
            "UPDATE repair_orders SET priority = ? WHERE id = ?",
            (clean_priority, repair_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="repair_order.reprioritise",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "from": order["priority"],
                "to": clean_priority,
            },
        )
        return repair_order_row(conn, repair_order_id)


def cancel_repair_order(db: Database, *, actor: str, repair_order_id: int, reason: str) -> Row:
    """Cancel an open order, releasing its claim on the damaged pool.

    Units raised from quarantine go back onto that shelf when it is
    still usable and has capacity; otherwise they stay unlocated
    damaged stock for the next put-away, and the returned row says so
    in ``returned_to_location``. Parts already consumed stay consumed
    and costed -- they were fitted or used finding the fault.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        order = repair_order_row(conn, repair_order_id)
        _transition(order, OPEN_REPAIR_STATUSES, "be cancelled")
        returned = False
        if order["from_location_id"] is not None:
            from standfast.errors import StandfastError
            from standfast.yards import check_location_capacity, require_usable_location

            try:
                location = require_usable_location(conn, int(order["from_location_id"]))
                check_location_capacity(location, int(order["quantity"]))
            except StandfastError:
                location = None
            if location is not None:
                conn.execute(
                    "INSERT INTO component_locations (component_id, location_id,"
                    " condition_pool, quantity, updated_at)"
                    " VALUES (?, ?, 'damaged', ?, ?)"
                    " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
                    " quantity = quantity + excluded.quantity,"
                    " updated_at = excluded.updated_at",
                    (
                        order["component_id"],
                        order["from_location_id"],
                        order["quantity"],
                        db.now_iso(),
                    ),
                )
                returned = True
        conn.execute(
            "UPDATE repair_orders SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, repair_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="repair_order.cancel",
            entity_type="repair_order",
            entity_id=repair_order_id,
            detail={
                "reference": order["reference"],
                "from": order["status"],
                "reason": clean_reason,
                "returned_to_location": returned,
            },
        )
        row = repair_order_row(conn, repair_order_id)
    row["returned_to_location"] = returned
    return row
