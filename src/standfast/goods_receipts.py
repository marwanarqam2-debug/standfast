"""Goods receipts: stock arriving against a purchase order.

A receipt is one delivery against one sent order. It may fulfil the
order in full or in part; the order stays ``part_received`` until
every line is complete. Over-receipt is refused with the exact
outstanding quantity -- the yard does not silently accept (and pay
for) stock it did not order. Receiving increases owned stock
(``stock_total``) in the same transaction as the receipt record, so
the pools and the paperwork can never disagree, and the whole
receipt rolls back if any line is wrong.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.purchasing import purchase_order_row
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_positive_int, require_sku
from standfast.yard_stock import expected_in_yards, located_quantity
from standfast.yards import check_location_capacity, require_usable_location


def receipt_row(conn: sqlite3.Connection, receipt_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT gr.*, po.reference AS purchase_order_reference,"
        " po.status AS purchase_order_status, s.name AS supplier_name"
        " FROM goods_receipts gr"
        " JOIN purchase_orders po ON po.id = gr.purchase_order_id"
        " JOIN suppliers s ON s.id = po.supplier_id WHERE gr.id = ?",
        (receipt_id,),
    )
    if row is None:
        raise NotFoundError(
            f"goods receipt {receipt_id} does not exist", code="goods_receipt_not_found"
        )
    row["lines"] = fetch_all(
        conn,
        "SELECT grl.*, c.sku, c.name AS component_name, l.code AS location_code"
        " FROM goods_receipt_lines grl"
        " JOIN components c ON c.id = grl.component_id"
        " LEFT JOIN yard_locations l ON l.id = grl.location_id"
        " WHERE grl.goods_receipt_id = ? ORDER BY c.sku",
        (receipt_id,),
    )
    row["total_quantity"] = sum(int(line["quantity"]) for line in row["lines"])
    return row


def get_goods_receipt(db: Database, receipt_id: int) -> Row:
    with db.read() as conn:
        return receipt_row(conn, receipt_id)


def list_goods_receipts(db: Database, *, purchase_order_id: int | None = None) -> list[Row]:
    with db.read() as conn:
        if purchase_order_id is not None:
            purchase_order_row(conn, purchase_order_id)
        rows = fetch_all(
            conn,
            "SELECT gr.*, po.reference AS purchase_order_reference,"
            " COALESCE(SUM(grl.quantity), 0) AS total_quantity"
            " FROM goods_receipts gr"
            " JOIN purchase_orders po ON po.id = gr.purchase_order_id"
            " LEFT JOIN goods_receipt_lines grl ON grl.goods_receipt_id = gr.id"
            " WHERE (? IS NULL OR gr.purchase_order_id = ?)"
            " GROUP BY gr.id ORDER BY gr.received_on, gr.id",
            (purchase_order_id, purchase_order_id),
        )
    return rows


def receive_purchase_order(
    db: Database,
    *,
    actor: str,
    purchase_order_id: int,
    lines: Sequence[tuple[str, int]],
    received_on: date | None = None,
    location_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Record a delivery against a sent or part-received order.

    ``lines`` is ``(sku, quantity)`` pairs. Every line is checked
    before anything is written: the component must be on the order,
    the quantity positive and no more than the line's outstanding
    quantity, and a component may appear only once per receipt.

    With ``location_id`` every received unit is put away serviceable
    at that location in the same transaction: the location must be
    usable and have capacity for the whole delivery, and the located
    total must still reconcile with the stock pools afterwards. If
    any of that fails, the receipt itself is refused too -- goods are
    never booked in but left nowhere.
    """
    actor = require_actor(actor)
    received = received_on or date.today()
    if not lines:
        raise ValidationError("a receipt needs at least one line", code="receipt_empty")
    cleaned: list[tuple[str, int]] = []
    seen: set[str] = set()
    for sku, quantity in lines:
        clean_sku = require_sku(sku)
        require_positive_int(quantity, field="quantity")
        if clean_sku in seen:
            raise ValidationError(
                f"{clean_sku} appears twice on this receipt; combine the quantities",
                code="receipt_line_duplicate",
            )
        seen.add(clean_sku)
        cleaned.append((clean_sku, quantity))
    with db.transaction() as conn:
        order = purchase_order_row(conn, purchase_order_id)
        if order["status"] not in ("sent", "part_received"):
            raise StateError(
                f"purchase order {order['reference']} is {order['status']} "
                "and cannot receive goods",
                code="purchase_order_transition_invalid",
            )
        if order["sent_on"] is not None and received.isoformat() < str(order["sent_on"]):
            raise ValidationError(
                f"received date {received.isoformat()} is before the order was "
                f"sent ({order['sent_on']})",
                code="date_range_invalid",
            )
        order_lines = {str(line["sku"]): line for line in order["lines"]}
        for clean_sku, quantity in cleaned:
            line = order_lines.get(clean_sku)
            if line is None:
                raise ValidationError(
                    f"{clean_sku} is not on purchase order {order['reference']}",
                    code="receipt_line_not_on_order",
                )
            outstanding = int(line["outstanding_quantity"])
            if quantity > outstanding:
                raise ConflictError(
                    f"receiving {quantity} unit(s) of {clean_sku} would over-receive "
                    f"{order['reference']}: only {outstanding} outstanding",
                    code="receipt_exceeds_outstanding",
                )
        location = None
        if location_id is not None:
            location = require_usable_location(conn, location_id)
            check_location_capacity(location, sum(qty for _, qty in cleaned))
            for clean_sku, quantity in cleaned:
                component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
                assert component is not None
                located = located_quantity(conn, int(component["id"]), "serviceable")
                expected_after = expected_in_yards(conn, component, "serviceable") + quantity
                if located + quantity > expected_after:
                    raise ConflictError(
                        f"putting away {quantity} unit(s) of {clean_sku} would locate "
                        f"{located + quantity}, but only {expected_after} will be "
                        "expected in yards; reconcile locations first",
                        code="location_exceeds_stock",
                    )
        cursor = conn.execute(
            "INSERT INTO goods_receipts (reference, purchase_order_id, received_on,"
            " received_by, notes, created_at) VALUES ('pending', ?, ?, ?, ?, ?)",
            (
                purchase_order_id,
                received.isoformat(),
                actor,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        receipt_id = int(cursor.lastrowid or 0)
        reference = f"GRN-{receipt_id:06d}"
        conn.execute(
            "UPDATE goods_receipts SET reference = ? WHERE id = ?", (reference, receipt_id)
        )
        for clean_sku, quantity in cleaned:
            line = order_lines[clean_sku]
            conn.execute(
                "INSERT INTO goods_receipt_lines (goods_receipt_id, purchase_order_line_id,"
                " component_id, quantity, location_id) VALUES (?, ?, ?, ?, ?)",
                (receipt_id, line["id"], line["component_id"], quantity, location_id),
            )
            conn.execute(
                "UPDATE purchase_order_lines SET received_quantity = received_quantity + ?"
                " WHERE id = ?",
                (quantity, line["id"]),
            )
            conn.execute(
                "UPDATE components SET stock_total = stock_total + ? WHERE id = ?",
                (quantity, line["component_id"]),
            )
        if location is not None:
            for clean_sku, quantity in cleaned:
                line = order_lines[clean_sku]
                conn.execute(
                    "INSERT INTO component_locations (component_id, location_id,"
                    " condition_pool, quantity, updated_at)"
                    " VALUES (?, ?, 'serviceable', ?, ?)"
                    " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
                    " quantity = quantity + excluded.quantity,"
                    " updated_at = excluded.updated_at",
                    (line["component_id"], location_id, quantity, db.now_iso()),
                )
        updated = purchase_order_row(conn, purchase_order_id)
        new_status = "received" if int(updated["outstanding_quantity"]) == 0 else "part_received"
        conn.execute(
            "UPDATE purchase_orders SET status = ? WHERE id = ?",
            (new_status, purchase_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="goods_receipt.create",
            entity_type="goods_receipt",
            entity_id=receipt_id,
            detail={
                "reference": reference,
                "purchase_order": order["reference"],
                "received_on": received.isoformat(),
                "lines": [{"sku": sku, "quantity": qty} for sku, qty in cleaned],
                "location_id": location_id,
            },
        )
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.receive",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            detail={
                "reference": order["reference"],
                "receipt": reference,
                "from": order["status"],
                "to": new_status,
            },
        )
        return receipt_row(conn, receipt_id)
