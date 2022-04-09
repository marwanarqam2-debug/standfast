"""Purchase orders: buying replacement stock from suppliers.

An order is drafted against one active supplier, priced line by line
from the supplier's price list (snapshotted, so re-pricing never
rewrites a placed order), then sent. Goods arrive through
:mod:`standfast.goods_receipts`, possibly in parts; the order is
``part_received`` until every line is fulfilled, then ``received``.
Cancelling is possible from draft or sent, and from part-received it
cancels only the outstanding remainder -- stock already received
stays received. Tax is charged once on the subtotal in basis points,
rounded half up, exactly as on invoices and quotes.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.billing import tax_cents
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.suppliers import price_for, require_active_supplier, supplier_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_tax_rate_basis_points,
    require_text,
)

PURCHASE_ORDER_STATUSES = ("draft", "sent", "part_received", "received", "cancelled")
OPEN_PURCHASE_ORDER_STATUSES = ("draft", "sent", "part_received")


def purchase_order_row(conn: sqlite3.Connection, purchase_order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT po.*, s.name AS supplier_name FROM purchase_orders po"
        " JOIN suppliers s ON s.id = po.supplier_id WHERE po.id = ?",
        (purchase_order_id,),
    )
    if row is None:
        raise NotFoundError(
            f"purchase order {purchase_order_id} does not exist",
            code="purchase_order_not_found",
        )
    row["lines"] = fetch_all(
        conn,
        "SELECT pol.*, c.sku, c.name AS component_name FROM purchase_order_lines pol"
        " JOIN components c ON c.id = pol.component_id"
        " WHERE pol.purchase_order_id = ? ORDER BY c.sku",
        (purchase_order_id,),
    )
    for line in row["lines"]:
        line["outstanding_quantity"] = int(line["quantity"]) - int(line["received_quantity"])
    row["ordered_quantity"] = sum(int(line["quantity"]) for line in row["lines"])
    row["received_quantity"] = sum(int(line["received_quantity"]) for line in row["lines"])
    row["outstanding_quantity"] = row["ordered_quantity"] - row["received_quantity"]
    row["outstanding_value_cents"] = sum(
        int(line["outstanding_quantity"]) * int(line["unit_price_cents"]) for line in row["lines"]
    )
    row["received_value_cents"] = sum(
        int(line["received_quantity"]) * int(line["unit_price_cents"]) for line in row["lines"]
    )
    return row


def _recompute_totals(conn: sqlite3.Connection, purchase_order_id: int) -> None:
    row = fetch_one(
        conn,
        "SELECT tax_rate_basis_points FROM purchase_orders WHERE id = ?",
        (purchase_order_id,),
    )
    assert row is not None
    subtotal_row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(amount_cents), 0) AS subtotal FROM purchase_order_lines"
        " WHERE purchase_order_id = ?",
        (purchase_order_id,),
    )
    subtotal = int(subtotal_row["subtotal"]) if subtotal_row is not None else 0
    tax = tax_cents(subtotal, int(row["tax_rate_basis_points"]))
    conn.execute(
        "UPDATE purchase_orders SET subtotal_cents = ?, tax_cents = ?, total_cents = ?"
        " WHERE id = ?",
        (subtotal, tax, subtotal + tax, purchase_order_id),
    )


def create_purchase_order(
    db: Database,
    *,
    actor: str,
    supplier_id: int,
    tax_rate_basis_points: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_tax_rate_basis_points(tax_rate_basis_points)
    with db.transaction() as conn:
        supplier = require_active_supplier(conn, supplier_id)
        cursor = conn.execute(
            "INSERT INTO purchase_orders (reference, supplier_id, tax_rate_basis_points,"
            " notes, created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?)",
            (
                supplier_id,
                tax_rate_basis_points,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        order_id = int(cursor.lastrowid or 0)
        reference = f"PO-{order_id:06d}"
        conn.execute("UPDATE purchase_orders SET reference = ? WHERE id = ?", (reference, order_id))
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.create",
            entity_type="purchase_order",
            entity_id=order_id,
            detail={"reference": reference, "supplier": supplier["name"]},
        )
        return purchase_order_row(conn, order_id)


def get_purchase_order(db: Database, purchase_order_id: int) -> Row:
    with db.read() as conn:
        return purchase_order_row(conn, purchase_order_id)


def list_purchase_orders(
    db: Database, *, status: str | None = None, supplier_id: int | None = None
) -> list[Row]:
    if status is not None:
        status = require_choice(status, PURCHASE_ORDER_STATUSES, field="purchase order status")
    with db.read() as conn:
        if supplier_id is not None:
            supplier_row(conn, supplier_id)
        rows = fetch_all(
            conn,
            "SELECT po.*, s.name AS supplier_name,"
            " COALESCE(SUM(pol.quantity), 0) AS ordered_quantity,"
            " COALESCE(SUM(pol.received_quantity), 0) AS received_quantity"
            " FROM purchase_orders po JOIN suppliers s ON s.id = po.supplier_id"
            " LEFT JOIN purchase_order_lines pol ON pol.purchase_order_id = po.id"
            " WHERE (? IS NULL OR po.status = ?) AND (? IS NULL OR po.supplier_id = ?)"
            " GROUP BY po.id ORDER BY po.id DESC",
            (status, status, supplier_id, supplier_id),
        )
    for row in rows:
        row["outstanding_quantity"] = int(row["ordered_quantity"]) - int(row["received_quantity"])
    return rows


def _draft_order(conn: sqlite3.Connection, purchase_order_id: int, action: str) -> Row:
    order = purchase_order_row(conn, purchase_order_id)
    if order["status"] != "draft":
        raise StateError(
            f"purchase order {order['reference']} is {order['status']}; "
            f"only a draft order can {action}",
            code="purchase_order_transition_invalid",
        )
    return order


def add_purchase_order_line(
    db: Database,
    *,
    actor: str,
    purchase_order_id: int,
    sku: str,
    quantity: int,
    unit_price_cents: int | None = None,
) -> Row:
    """Add a line to a draft order, snapshotting the supplier price.

    The price defaults to the supplier's active price list; an
    explicit price overrides it for a one-off deal. Adding a component
    already on the order increases its quantity, but only at the same
    unit price -- two prices for one component on one order would
    make receipts ambiguous. Minimum order quantities from the price
    list are enforced on the resulting line quantity.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    if unit_price_cents is not None:
        require_non_negative_cents(unit_price_cents, field="unit price")
    with db.transaction() as conn:
        order = _draft_order(conn, purchase_order_id, "take new lines")
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if component["status"] != "active":
            raise ConflictError(
                f"component {clean_sku} is retired and cannot be ordered",
                code="component_retired",
            )
        price = price_for(
            conn, supplier_id=int(order["supplier_id"]), component_id=int(component["id"])
        )
        if unit_price_cents is None:
            if price is None:
                raise ValidationError(
                    f"supplier {order['supplier_name']!r} has no active price for "
                    f"{clean_sku}; give --unit-price or set a price first",
                    code="supplier_price_missing",
                )
            unit_price_cents = int(price["unit_price_cents"])
        existing = fetch_one(
            conn,
            "SELECT * FROM purchase_order_lines WHERE purchase_order_id = ? AND component_id = ?",
            (purchase_order_id, component["id"]),
        )
        new_quantity = quantity + (int(existing["quantity"]) if existing is not None else 0)
        if price is not None and new_quantity < int(price["minimum_order_quantity"]):
            raise ConflictError(
                f"supplier {order['supplier_name']!r} requires at least "
                f"{price['minimum_order_quantity']} unit(s) of {clean_sku} per order; "
                f"line would be {new_quantity}",
                code="below_minimum_order_quantity",
            )
        if existing is not None:
            if int(existing["unit_price_cents"]) != unit_price_cents:
                raise ConflictError(
                    f"{clean_sku} is already on {order['reference']} at "
                    f"{existing['unit_price_cents']} cents; cannot add at "
                    f"{unit_price_cents} cents",
                    code="purchase_order_line_price_mismatch",
                )
            conn.execute(
                "UPDATE purchase_order_lines SET quantity = ?, amount_cents = ? WHERE id = ?",
                (new_quantity, new_quantity * unit_price_cents, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO purchase_order_lines (purchase_order_id, component_id, quantity,"
                " unit_price_cents, amount_cents, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    purchase_order_id,
                    component["id"],
                    quantity,
                    unit_price_cents,
                    quantity * unit_price_cents,
                    db.now_iso(),
                ),
            )
        _recompute_totals(conn, purchase_order_id)
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.line_add",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            detail={
                "reference": order["reference"],
                "sku": clean_sku,
                "quantity": quantity,
                "unit_price_cents": unit_price_cents,
            },
        )
        return purchase_order_row(conn, purchase_order_id)


def remove_purchase_order_line(
    db: Database, *, actor: str, purchase_order_id: int, sku: str
) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        order = _draft_order(conn, purchase_order_id, "lose lines")
        component = fetch_one(conn, "SELECT id FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        cursor = conn.execute(
            "DELETE FROM purchase_order_lines WHERE purchase_order_id = ? AND component_id = ?",
            (purchase_order_id, component["id"]),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"{clean_sku} is not on purchase order {order['reference']}",
                code="purchase_order_line_not_found",
            )
        _recompute_totals(conn, purchase_order_id)
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.line_remove",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            detail={"reference": order["reference"], "sku": clean_sku},
        )
        return purchase_order_row(conn, purchase_order_id)


def send_purchase_order(
    db: Database,
    *,
    actor: str,
    purchase_order_id: int,
    sent_on: date | None = None,
    expected_on: date | None = None,
) -> Row:
    """Send a draft order to its supplier.

    An order with no lines cannot be sent. The expected date defaults
    to the sent date plus the longest lead time on the supplier's
    price list for the ordered components (0 when a line was priced
    by hand), and may not precede the sent date.
    """
    actor = require_actor(actor)
    sent = sent_on or date.today()
    if expected_on is not None and expected_on < sent:
        raise ValidationError(
            f"expected date {expected_on.isoformat()} is before sent date {sent.isoformat()}",
            code="date_range_invalid",
        )
    with db.transaction() as conn:
        order = _draft_order(conn, purchase_order_id, "be sent")
        if not order["lines"]:
            raise StateError(
                f"purchase order {order['reference']} has no lines and cannot be sent",
                code="purchase_order_empty",
            )
        require_active_supplier(conn, int(order["supplier_id"]))
        if expected_on is None:
            lead_row = fetch_one(
                conn,
                "SELECT COALESCE(MAX(sc.lead_days), 0) AS lead FROM purchase_order_lines pol"
                " LEFT JOIN supplier_components sc"
                "   ON sc.supplier_id = ? AND sc.component_id = pol.component_id"
                "  AND sc.status = 'active'"
                " WHERE pol.purchase_order_id = ?",
                (order["supplier_id"], purchase_order_id),
            )
            lead_days = int(lead_row["lead"]) if lead_row is not None else 0
            expected_on = sent + timedelta(days=lead_days)
        conn.execute(
            "UPDATE purchase_orders SET status = 'sent', sent_on = ?, expected_on = ? WHERE id = ?",
            (sent.isoformat(), expected_on.isoformat(), purchase_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.send",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            detail={
                "reference": order["reference"],
                "sent_on": sent.isoformat(),
                "expected_on": expected_on.isoformat(),
                "total_cents": order["total_cents"],
            },
        )
        return purchase_order_row(conn, purchase_order_id)


def cancel_purchase_order(
    db: Database,
    *,
    actor: str,
    purchase_order_id: int,
    reason: str,
    cancelled_on: date | None = None,
) -> Row:
    """Cancel an order, or only its outstanding remainder.

    Draft and sent orders cancel outright. A part-received order
    cancels the unreceived remainder: goods already received stay in
    stock and on the receipt history, and the order's outstanding
    quantity stops counting as on-order. A fully received order
    cannot be cancelled -- there is nothing left to cancel.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    cancelled = cancelled_on or date.today()
    with db.transaction() as conn:
        order = purchase_order_row(conn, purchase_order_id)
        if order["status"] not in OPEN_PURCHASE_ORDER_STATUSES:
            raise StateError(
                f"purchase order {order['reference']} is {order['status']} and cannot be cancelled",
                code="purchase_order_transition_invalid",
            )
        conn.execute(
            "UPDATE purchase_orders SET status = 'cancelled', cancelled_on = ?,"
            " cancel_reason = ? WHERE id = ?",
            (cancelled.isoformat(), clean_reason, purchase_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="purchase_order.cancel",
            entity_type="purchase_order",
            entity_id=purchase_order_id,
            detail={
                "reference": order["reference"],
                "from": order["status"],
                "reason": clean_reason,
                "outstanding_quantity": order["outstanding_quantity"],
                "received_quantity": order["received_quantity"],
            },
        )
        return purchase_order_row(conn, purchase_order_id)
