"""Purchasing reports: reorder suggestions, supplier performance, ageing.

Reorder arithmetic, stated once: a component's *position* is its
available stock (owned minus damaged, lost and committed to live
hires) plus what is already on order (sent or part-received purchase
orders, outstanding quantities only). When the position falls below
the component's reorder point, the shortfall is the difference --
equivalently, serviceable stock on hand plus on-order against
committed demand plus the reorder buffer. Suggestions name the
cheapest active supplier price (shortest lead breaks ties) and round
the suggested quantity up to that supplier's minimum order.
"""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all


def reorder_suggestions(db: Database) -> list[Row]:
    """Components whose stock position has fallen below their point.

    A reorder point of 0 means "not configured" and never suggests.
    Exactly at the point is covered -- no suggestion. Retired
    components are excluded: the yard is running them down, not
    restocking them.
    """
    with db.read() as conn:
        components = fetch_all(
            conn,
            "SELECT ca.*, COALESCE(("
            " SELECT SUM(pol.quantity - pol.received_quantity)"
            " FROM purchase_order_lines pol"
            " JOIN purchase_orders po ON po.id = pol.purchase_order_id"
            " WHERE pol.component_id = ca.id"
            "   AND po.status IN ('sent', 'part_received')"
            "), 0) AS on_order"
            " FROM component_availability ca"
            " WHERE ca.status = 'active' AND ca.reorder_point > 0"
            " ORDER BY ca.sku",
        )
        prices = fetch_all(
            conn,
            "SELECT sc.*, s.name AS supplier_name FROM supplier_components sc"
            " JOIN suppliers s ON s.id = sc.supplier_id"
            " WHERE sc.status = 'active' AND s.status = 'active'"
            " ORDER BY sc.unit_price_cents, sc.lead_days, s.name",
        )
    best_price: dict[int, Row] = {}
    for candidate in prices:
        best_price.setdefault(int(candidate["component_id"]), candidate)
    rows: list[Row] = []
    for component in components:
        available = int(component["available"])
        on_order = int(component["on_order"])
        reorder_point = int(component["reorder_point"])
        position = available + on_order
        if position >= reorder_point:
            continue
        shortfall = reorder_point - position
        price: Row | None = best_price.get(int(component["id"]))
        suggested = shortfall
        if price is not None:
            suggested = max(shortfall, int(price["minimum_order_quantity"]))
        rows.append(
            {
                "sku": component["sku"],
                "component_name": component["name"],
                "stock_total": int(component["stock_total"]),
                "stock_damaged": int(component["stock_damaged"]),
                "stock_lost": int(component["stock_lost"]),
                "serviceable_on_hand": int(component["stock_total"])
                - int(component["stock_damaged"])
                - int(component["stock_lost"]),
                "committed_demand": int(component["committed"]),
                "available": available,
                "on_order": on_order,
                "reorder_point": reorder_point,
                "shortfall_quantity": shortfall,
                "suggested_quantity": suggested,
                "supplier_id": int(price["supplier_id"]) if price is not None else None,
                "supplier_name": price["supplier_name"] if price is not None else None,
                "unit_price_cents": int(price["unit_price_cents"]) if price is not None else None,
                "lead_days": int(price["lead_days"]) if price is not None else None,
                "minimum_order_quantity": int(price["minimum_order_quantity"])
                if price is not None
                else None,
                "estimated_cost_cents": suggested * int(price["unit_price_cents"])
                if price is not None
                else None,
            }
        )
    return rows


def supplier_report(db: Database) -> list[Row]:
    """Spend and lead-time performance per supplier.

    ``ordered_value_cents`` is the ex-tax value of orders actually
    sent and not cancelled; ``received_value_cents`` is the ex-tax
    value of goods received, including the received part of an order
    whose remainder was later cancelled. Actual lead time is measured
    sent-to-fully-received over completed orders, and on-time counts
    those whose last receipt landed on or before the expected date.
    Averages are rounded to one decimal; ``None`` means no data, not
    zero.
    """
    with db.read() as conn:
        suppliers = fetch_all(conn, "SELECT * FROM suppliers ORDER BY name")
        orders = fetch_all(
            conn,
            "SELECT po.*, COALESCE(SUM(pol.received_quantity * pol.unit_price_cents), 0)"
            " AS received_value, COALESCE(SUM((pol.quantity - pol.received_quantity)"
            " * pol.unit_price_cents), 0) AS outstanding_value"
            " FROM purchase_orders po"
            " LEFT JOIN purchase_order_lines pol ON pol.purchase_order_id = po.id"
            " GROUP BY po.id",
        )
        last_receipt = {
            int(row["purchase_order_id"]): str(row["last_received_on"])
            for row in fetch_all(
                conn,
                "SELECT purchase_order_id, MAX(received_on) AS last_received_on"
                " FROM goods_receipts GROUP BY purchase_order_id",
            )
        }
        promised = {
            int(row["supplier_id"]): row
            for row in fetch_all(
                conn,
                "SELECT supplier_id, COUNT(*) AS priced,"
                " AVG(lead_days) AS avg_lead FROM supplier_components"
                " WHERE status = 'active' GROUP BY supplier_id",
            )
        }
    rows: list[Row] = []
    for supplier in suppliers:
        supplier_id = int(supplier["id"])
        mine = [order for order in orders if int(order["supplier_id"]) == supplier_id]
        sent = [order for order in mine if order["sent_on"] is not None]
        live = [order for order in sent if order["status"] != "cancelled"]
        completed = [order for order in mine if order["status"] == "received"]
        lead_days: list[int] = []
        on_time = 0
        for order in completed:
            received_on = last_receipt.get(int(order["id"]))
            if received_on is None or order["sent_on"] is None:
                continue
            lead_days.append(
                (date.fromisoformat(received_on) - date.fromisoformat(str(order["sent_on"]))).days
            )
            if order["expected_on"] is not None and received_on <= str(order["expected_on"]):
                on_time += 1
        price_row = promised.get(supplier_id)
        rows.append(
            {
                "supplier_id": supplier_id,
                "supplier_name": supplier["name"],
                "status": supplier["status"],
                "priced_components": int(price_row["priced"]) if price_row else 0,
                "promised_lead_days": round(float(price_row["avg_lead"]), 1)
                if price_row and price_row["avg_lead"] is not None
                else None,
                "orders_sent": len(sent),
                "open_orders": sum(
                    1 for order in mine if order["status"] in ("sent", "part_received")
                ),
                "orders_received": len(completed),
                "ordered_value_cents": sum(int(order["subtotal_cents"]) for order in live),
                "received_value_cents": sum(int(order["received_value"]) for order in mine),
                "outstanding_value_cents": sum(
                    int(order["outstanding_value"])
                    for order in mine
                    if order["status"] in ("sent", "part_received")
                ),
                "actual_lead_days": round(sum(lead_days) / len(lead_days), 1)
                if lead_days
                else None,
                "on_time_orders": on_time,
                "on_time_percent": round(100.0 * on_time / len(lead_days), 1)
                if lead_days
                else None,
            }
        )
    return rows


def purchase_order_ageing(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open orders by how long they have been outstanding.

    Only sent and part-received orders age; drafts have not been
    promised to anyone and received/cancelled orders are done. Age
    counts from the sent date, overdue from the expected date: an
    order expected today is not yet overdue. Buckets are ``not_due``,
    ``overdue_1_7``, ``overdue_8_30`` and ``overdue_31_plus`` days.
    Most overdue first, so the top of the list is who to chase.
    """
    today = as_of or date.today()
    with db.read() as conn:
        orders = fetch_all(
            conn,
            "SELECT po.*, s.name AS supplier_name,"
            " COALESCE(SUM(pol.quantity - pol.received_quantity), 0)"
            " AS outstanding_quantity,"
            " COALESCE(SUM((pol.quantity - pol.received_quantity)"
            " * pol.unit_price_cents), 0) AS outstanding_value_cents"
            " FROM purchase_orders po JOIN suppliers s ON s.id = po.supplier_id"
            " LEFT JOIN purchase_order_lines pol ON pol.purchase_order_id = po.id"
            " WHERE po.status IN ('sent', 'part_received')"
            " GROUP BY po.id ORDER BY po.expected_on, po.id",
        )
    rows: list[Row] = []
    for order in orders:
        sent_on = date.fromisoformat(str(order["sent_on"]))
        expected_on = (
            date.fromisoformat(str(order["expected_on"]))
            if order["expected_on"] is not None
            else None
        )
        days_overdue = max(0, (today - expected_on).days) if expected_on else 0
        if days_overdue == 0:
            bucket = "not_due"
        elif days_overdue <= 7:
            bucket = "overdue_1_7"
        elif days_overdue <= 30:
            bucket = "overdue_8_30"
        else:
            bucket = "overdue_31_plus"
        rows.append(
            {
                "purchase_order_id": int(order["id"]),
                "reference": order["reference"],
                "supplier_name": order["supplier_name"],
                "status": order["status"],
                "sent_on": order["sent_on"],
                "expected_on": order["expected_on"],
                "age_days": (today - sent_on).days,
                "days_overdue": days_overdue,
                "bucket": bucket,
                "outstanding_quantity": int(order["outstanding_quantity"]),
                "outstanding_value_cents": int(order["outstanding_value_cents"]),
                "total_cents": int(order["total_cents"]),
            }
        )
    rows.sort(key=lambda row: (-int(row["days_overdue"]), str(row["reference"])))
    return rows
