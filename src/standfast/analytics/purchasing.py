"""Purchasing analytics: reorder suggestions, supplier performance, ageing.

Rewritten set-based when reporting consolidated into
:mod:`standfast.analytics` -- each report is now one aggregate query
instead of loading orders/prices and grouping in Python.

Reorder arithmetic, stated once: a component's *position* is its
available stock (owned minus damaged, lost and committed) plus what
is already on order (sent/part-received, outstanding only). Below
the reorder point, the shortfall is the difference; suggestions name
the cheapest active supplier price (shortest lead breaks ties) and
round up to that supplier's minimum order. A point of 0 is
unconfigured and never suggests; exactly at the point is covered;
retired components are excluded.
"""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all


def reorder_suggestions(db: Database) -> list[Row]:
    """Components whose stock position has fallen below their point."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "WITH on_order AS ("
            " SELECT pol.component_id, SUM(pol.quantity - pol.received_quantity) AS qty"
            " FROM purchase_order_lines pol"
            " JOIN purchase_orders po ON po.id = pol.purchase_order_id"
            " WHERE po.status IN ('sent', 'part_received') GROUP BY pol.component_id),"
            " best AS ("
            " SELECT sc.*, s.name AS supplier_name,"
            "  ROW_NUMBER() OVER (PARTITION BY sc.component_id"
            "    ORDER BY sc.unit_price_cents, sc.lead_days, s.name) AS rank"
            " FROM supplier_components sc JOIN suppliers s ON s.id = sc.supplier_id"
            " WHERE sc.status = 'active' AND s.status = 'active')"
            " SELECT ca.sku, ca.name AS component_name, ca.stock_total, ca.stock_damaged,"
            "  ca.stock_lost,"
            "  ca.stock_total - ca.stock_damaged - ca.stock_lost AS serviceable_on_hand,"
            "  ca.committed AS committed_demand, ca.available,"
            "  COALESCE(oo.qty, 0) AS on_order, ca.reorder_point,"
            "  ca.reorder_point - ca.available - COALESCE(oo.qty, 0) AS shortfall_quantity,"
            "  b.supplier_id, b.supplier_name, b.unit_price_cents, b.lead_days,"
            "  b.minimum_order_quantity"
            " FROM component_availability ca"
            " LEFT JOIN on_order oo ON oo.component_id = ca.id"
            " LEFT JOIN best b ON b.component_id = ca.id AND b.rank = 1"
            " WHERE ca.status = 'active' AND ca.reorder_point > 0"
            "   AND ca.available + COALESCE(oo.qty, 0) < ca.reorder_point"
            " ORDER BY ca.sku",
        )
    for row in rows:
        suggested = int(row["shortfall_quantity"])
        if row["minimum_order_quantity"] is not None:
            suggested = max(suggested, int(row["minimum_order_quantity"]))
        row["suggested_quantity"] = suggested
        row["estimated_cost_cents"] = (
            suggested * int(row["unit_price_cents"])
            if row["unit_price_cents"] is not None
            else None
        )
        for key in (
            "stock_total",
            "stock_damaged",
            "stock_lost",
            "serviceable_on_hand",
            "committed_demand",
            "available",
            "on_order",
            "reorder_point",
            "shortfall_quantity",
        ):
            row[key] = int(row[key])
        for key in ("supplier_id", "unit_price_cents", "lead_days", "minimum_order_quantity"):
            row[key] = int(row[key]) if row[key] is not None else None
    return rows


def supplier_report(db: Database) -> list[Row]:
    """Spend and lead-time performance per supplier.

    ``ordered_value_cents`` is ex-tax value of orders sent and not
    cancelled; ``received_value_cents`` includes the received part of
    an order whose remainder was cancelled. Lead time is
    sent-to-fully-received over completed orders; on-time counts
    last receipts on or before the expected date. Averages round to
    one decimal; ``None`` means no data, not zero.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "WITH lines AS ("
            " SELECT purchase_order_id,"
            "  SUM(received_quantity * unit_price_cents) AS received_value,"
            "  SUM((quantity - received_quantity) * unit_price_cents) AS outstanding_value"
            " FROM purchase_order_lines GROUP BY purchase_order_id),"
            " receipts AS ("
            " SELECT purchase_order_id, MAX(received_on) AS last_received_on"
            " FROM goods_receipts GROUP BY purchase_order_id),"
            " priced AS ("
            " SELECT supplier_id, COUNT(*) AS n, AVG(lead_days) AS avg_lead"
            " FROM supplier_components WHERE status = 'active' GROUP BY supplier_id)"
            " SELECT s.id AS supplier_id, s.name AS supplier_name, s.status,"
            "  COALESCE(p.n, 0) AS priced_components, p.avg_lead,"
            "  COALESCE(SUM(CASE WHEN po.sent_on IS NOT NULL THEN 1 ELSE 0 END), 0)"
            "    AS orders_sent,"
            "  COALESCE(SUM(CASE WHEN po.status IN ('sent', 'part_received')"
            "    THEN 1 ELSE 0 END), 0) AS open_orders,"
            "  COALESCE(SUM(CASE WHEN po.status = 'received' THEN 1 ELSE 0 END), 0)"
            "    AS orders_received,"
            "  COALESCE(SUM(CASE WHEN po.sent_on IS NOT NULL AND po.status != 'cancelled'"
            "    THEN po.subtotal_cents ELSE 0 END), 0) AS ordered_value_cents,"
            "  COALESCE(SUM(COALESCE(l.received_value, 0)), 0) AS received_value_cents,"
            "  COALESCE(SUM(CASE WHEN po.status IN ('sent', 'part_received')"
            "    THEN COALESCE(l.outstanding_value, 0) ELSE 0 END), 0)"
            "    AS outstanding_value_cents,"
            "  AVG(CASE WHEN po.status = 'received' AND r.last_received_on IS NOT NULL"
            "        AND po.sent_on IS NOT NULL"
            "       THEN julianday(r.last_received_on) - julianday(po.sent_on) END)"
            "    AS actual_lead,"
            "  COALESCE(SUM(CASE WHEN po.status = 'received'"
            "        AND r.last_received_on IS NOT NULL AND po.sent_on IS NOT NULL"
            "        AND po.expected_on IS NOT NULL"
            "        AND r.last_received_on <= po.expected_on THEN 1 ELSE 0 END), 0)"
            "    AS on_time_orders,"
            "  COALESCE(SUM(CASE WHEN po.status = 'received'"
            "        AND r.last_received_on IS NOT NULL AND po.sent_on IS NOT NULL"
            "       THEN 1 ELSE 0 END), 0) AS lead_samples"
            " FROM suppliers s"
            " LEFT JOIN purchase_orders po ON po.supplier_id = s.id"
            " LEFT JOIN lines l ON l.purchase_order_id = po.id"
            " LEFT JOIN receipts r ON r.purchase_order_id = po.id"
            " LEFT JOIN priced p ON p.supplier_id = s.id"
            " GROUP BY s.id ORDER BY s.name",
        )
    result: list[Row] = []
    for row in rows:
        samples = int(row.pop("lead_samples"))
        actual_lead = row.pop("actual_lead")
        avg_lead = row.pop("avg_lead")
        result.append(
            {
                "supplier_id": int(row["supplier_id"]),
                "supplier_name": row["supplier_name"],
                "status": row["status"],
                "priced_components": int(row["priced_components"]),
                "promised_lead_days": round(float(avg_lead), 1) if avg_lead is not None else None,
                "orders_sent": int(row["orders_sent"]),
                "open_orders": int(row["open_orders"]),
                "orders_received": int(row["orders_received"]),
                "ordered_value_cents": int(row["ordered_value_cents"]),
                "received_value_cents": int(row["received_value_cents"]),
                "outstanding_value_cents": int(row["outstanding_value_cents"]),
                "actual_lead_days": round(float(actual_lead), 1)
                if actual_lead is not None
                else None,
                "on_time_orders": int(row["on_time_orders"]),
                "on_time_percent": round(100.0 * int(row["on_time_orders"]) / samples, 1)
                if samples
                else None,
            }
        )
    return result


def purchase_order_ageing(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open orders by how long they have been outstanding.

    Only sent/part-received orders age. Age counts from sent,
    overdue from expected (expected today is not overdue). Buckets:
    ``not_due``, ``overdue_1_7``, ``overdue_8_30``, ``overdue_31_plus``.
    Most overdue first -- the top of the list is who to chase.
    """
    today = (as_of or date.today()).isoformat()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT po.id AS purchase_order_id, po.reference, s.name AS supplier_name,"
            " po.status, po.sent_on, po.expected_on,"
            " CAST(julianday(?) - julianday(po.sent_on) AS INTEGER) AS age_days,"
            " MAX(0, CAST(julianday(?) - julianday(po.expected_on) AS INTEGER))"
            "   AS days_overdue,"
            " COALESCE(SUM(pol.quantity - pol.received_quantity), 0)"
            "   AS outstanding_quantity,"
            " COALESCE(SUM((pol.quantity - pol.received_quantity)"
            "   * pol.unit_price_cents), 0) AS outstanding_value_cents,"
            " po.total_cents"
            " FROM purchase_orders po JOIN suppliers s ON s.id = po.supplier_id"
            " LEFT JOIN purchase_order_lines pol ON pol.purchase_order_id = po.id"
            " WHERE po.status IN ('sent', 'part_received')"
            " GROUP BY po.id ORDER BY days_overdue DESC, po.reference",
            (today, today),
        )
    for row in rows:
        overdue = int(row["days_overdue"])
        row["bucket"] = (
            "not_due"
            if overdue == 0
            else "overdue_1_7"
            if overdue <= 7
            else "overdue_8_30"
            if overdue <= 30
            else "overdue_31_plus"
        )
        # Keep the historical key order for text output.
        ordered = {
            key: row[key]
            for key in (
                "purchase_order_id",
                "reference",
                "supplier_name",
                "status",
                "sent_on",
                "expected_on",
                "age_days",
                "days_overdue",
            )
        }
        ordered["bucket"] = row["bucket"]
        for key in ("outstanding_quantity", "outstanding_value_cents", "total_cents"):
            ordered[key] = int(row[key])
        row.clear()
        row.update(ordered)
    return rows
