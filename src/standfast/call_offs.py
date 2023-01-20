"""Call-off orders: standing instructions against a framework contract.

Lifecycle: draft -> placed -> fulfilled (a draft hire now exists) or
cancelled. Placing checks the contract is live for the required
period; fulfilling creates the hire under the contract -- lines priced
through the contract rate card -- and links it back, atomically. The
hire is a draft: reserving stock stays an explicit yard decision.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.contracts import contract_row, require_live_contract
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, get_hire
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_positive_int,
    require_sku,
    require_text,
)

CALL_OFF_STATUSES = ("draft", "placed", "fulfilled", "cancelled")


def _order_row(conn: sqlite3.Connection, order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT o.*, c.reference AS contract_reference, c.customer_id,"
        " cu.name AS customer_name, h.reference AS hire_reference"
        " FROM call_off_orders o JOIN contracts c ON c.id = o.contract_id"
        " JOIN customers cu ON cu.id = c.customer_id"
        " LEFT JOIN hires h ON h.id = o.hire_id WHERE o.id = ?",
        (order_id,),
    )
    if row is None:
        raise NotFoundError(f"call-off order {order_id} does not exist", code="call_off_not_found")
    row["lines"] = fetch_all(
        conn,
        "SELECT l.*, comp.sku, comp.name AS component_name FROM call_off_lines l"
        " JOIN components comp ON comp.id = l.component_id"
        " WHERE l.call_off_order_id = ? ORDER BY comp.sku",
        (order_id,),
    )
    return row


def create_call_off(
    db: Database,
    *,
    actor: str,
    contract_id: int,
    required_from: date,
    required_to: date,
    lines: list[tuple[str, int]],
    site_id: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_date_range(
        required_from, required_to, start_field="required from", end_field="required to"
    )
    if not lines:
        raise ValidationError("a call-off needs at least one line", code="call_off_no_lines")
    with db.transaction() as conn:
        contract = contract_row(conn, contract_id)
        if site_id is not None:
            site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
            if int(site["customer_id"]) != int(contract["customer_id"]):
                raise ValidationError(
                    f"site {site_id} belongs to customer {site['customer_id']}, "
                    f"not the contract customer {contract['customer_id']}",
                    code="site_customer_mismatch",
                )
        resolved: list[tuple[int, str, int]] = []
        seen: set[str] = set()
        for sku, quantity in lines:
            clean_sku = require_sku(sku)
            require_positive_int(quantity, field="quantity")
            if clean_sku in seen:
                raise ValidationError(
                    f"call-off lists {clean_sku} twice; combine the quantities",
                    code="call_off_duplicate_line",
                )
            seen.add(clean_sku)
            component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
            if component is None:
                raise NotFoundError(
                    f"component {clean_sku} does not exist", code="component_not_found"
                )
            if component["status"] != "active":
                raise ConflictError(
                    f"component {clean_sku} is retired and cannot be called off",
                    code="component_retired",
                )
            resolved.append((int(component["id"]), clean_sku, quantity))
        cursor = conn.execute(
            "INSERT INTO call_off_orders (reference, contract_id, required_from, required_to,"
            " site_id, notes, created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?)",
            (
                contract_id,
                required_from.isoformat(),
                required_to.isoformat(),
                site_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        order_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "call_off_orders", order_id, "CO")
        for component_id, _sku, quantity in resolved:
            conn.execute(
                "INSERT INTO call_off_lines (call_off_order_id, component_id, quantity)"
                " VALUES (?, ?, ?)",
                (order_id, component_id, quantity),
            )
        db.audit(
            conn,
            actor=actor,
            action="call_off.create",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": reference, "contract_id": contract_id, "lines": len(resolved)},
        )
        return _order_row(conn, order_id)


def get_call_off(db: Database, order_id: int) -> Row:
    with db.read() as conn:
        return _order_row(conn, order_id)


def list_call_offs(
    db: Database, *, contract_id: int | None = None, status: str | None = None
) -> list[Row]:
    if status is not None and status not in CALL_OFF_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(CALL_OFF_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        ids = fetch_all(
            conn,
            "SELECT id FROM call_off_orders"
            " WHERE (? IS NULL OR contract_id = ?) AND (? IS NULL OR status = ?)"
            " ORDER BY id",
            (contract_id, contract_id, status, status),
        )
        return [_order_row(conn, int(row["id"])) for row in ids]


def place_call_off(db: Database, *, actor: str, order_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] != "draft":
            raise StateError(
                f"call-off {order['reference']} is {order['status']} and cannot be placed",
                code="call_off_transition_invalid",
            )
        require_live_contract(
            conn,
            contract_id=int(order["contract_id"]),
            customer_id=int(order["customer_id"]),
            on_date=date.fromisoformat(str(order["required_from"])),
        )
        conn.execute(
            "UPDATE call_off_orders SET status = 'placed', placed_by = ?, placed_at = ?"
            " WHERE id = ?",
            (actor, db.now_iso(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="call_off.place",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": order["reference"]},
        )
        return _order_row(conn, order_id)


def cancel_call_off(db: Database, *, actor: str, order_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] not in ("draft", "placed"):
            raise StateError(
                f"call-off {order['reference']} is {order['status']} and cannot be cancelled",
                code="call_off_transition_invalid",
            )
        conn.execute(
            "UPDATE call_off_orders SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="call_off.cancel",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "reason": clean_reason},
        )
        return _order_row(conn, order_id)


def fulfil_call_off(db: Database, *, actor: str, order_id: int) -> Row:
    """Create the draft hire under the contract, atomically."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = _order_row(conn, order_id)
        if order["status"] != "placed":
            raise StateError(
                f"call-off {order['reference']} is {order['status']}; "
                "only a placed call-off can be fulfilled",
                code="call_off_transition_invalid",
            )
        hire = create_hire(
            db,
            actor=actor,
            customer_id=int(order["customer_id"]),
            site_id=int(order["site_id"]) if order["site_id"] is not None else None,
            start_date=date.fromisoformat(str(order["required_from"])),
            expected_end_date=date.fromisoformat(str(order["required_to"])),
            notes=f"Call-off {order['reference']} under {order['contract_reference']}",
            contract_id=int(order["contract_id"]),
        )
        hire_id = int(hire["id"])
        for line in order["lines"]:
            add_line(
                db,
                actor=actor,
                hire_id=hire_id,
                sku=str(line["sku"]),
                quantity=int(line["quantity"]),
            )
        conn.execute(
            "UPDATE call_off_orders SET status = 'fulfilled', hire_id = ?,"
            " fulfilled_by = ?, fulfilled_at = ? WHERE id = ?",
            (hire_id, actor, db.now_iso(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="call_off.fulfil",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "hire_id": hire_id},
        )
        fulfilled = _order_row(conn, order_id)
    fulfilled["hire"] = get_hire(db, hire_id)
    return fulfilled


def _draft_order(conn: sqlite3.Connection, order_id: int) -> Row:
    order = _order_row(conn, order_id)
    if order["status"] != "draft":
        raise StateError(
            f"call-off {order['reference']} is {order['status']}; lines are locked",
            code="call_off_lines_locked",
        )
    return order


def add_call_off_line(db: Database, *, actor: str, order_id: int, sku: str, quantity: int) -> Row:
    """Add or increase a line on a draft call-off."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        order = _draft_order(conn, order_id)
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if component["status"] != "active":
            raise ConflictError(
                f"component {clean_sku} is retired and cannot be called off",
                code="component_retired",
            )
        conn.execute(
            "INSERT INTO call_off_lines (call_off_order_id, component_id, quantity)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT (call_off_order_id, component_id) DO UPDATE SET"
            " quantity = quantity + excluded.quantity",
            (order_id, component["id"], quantity),
        )
        db.audit(
            conn,
            actor=actor,
            action="call_off.line_add",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "sku": clean_sku, "quantity": quantity},
        )
        return _order_row(conn, order_id)


def remove_call_off_line(db: Database, *, actor: str, order_id: int, sku: str) -> Row:
    """Remove a line from a draft call-off; the last line stays.

    A call-off with no lines is meaningless, so removing the final
    line is refused -- cancel the order instead.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        order = _draft_order(conn, order_id)
        if len(order["lines"]) <= 1:
            raise StateError(
                f"call-off {order['reference']} has one line; cancel it instead",
                code="call_off_last_line",
            )
        cursor = conn.execute(
            "DELETE FROM call_off_lines WHERE call_off_order_id = ?"
            " AND component_id = (SELECT id FROM components WHERE sku = ?)",
            (order_id, clean_sku),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"call-off {order['reference']} has no line for {clean_sku}",
                code="call_off_line_not_found",
            )
        db.audit(
            conn,
            actor=actor,
            action="call_off.line_remove",
            entity_type="call_off_order",
            entity_id=order_id,
            detail={"reference": order["reference"], "sku": clean_sku},
        )
        return _order_row(conn, order_id)
