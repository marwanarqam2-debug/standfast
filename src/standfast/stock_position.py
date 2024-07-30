"""One home for a component's stock position and best supplier.

Reorder suggestions and forecast risk both need the same facts:
available stock, what is already on order, the reorder point, and
the cheapest active supplier price (shortest lead breaks ties).
Stated once here so the two reports can never disagree about what
the yard holds or what a unit costs to replace.
"""

from __future__ import annotations

import sqlite3

from standfast.store import Row, fetch_all

_INT_KEYS = (
    "component_id",
    "stock_total",
    "stock_damaged",
    "stock_lost",
    "stock_quarantined",
    "serviceable_on_hand",
    "committed_demand",
    "available",
    "on_order",
    "reorder_point",
    "replacement_cost_cents",
)
_OPTIONAL_INT_KEYS = ("supplier_id", "unit_price_cents", "lead_days", "minimum_order_quantity")


def stock_positions(conn: sqlite3.Connection) -> list[Row]:
    """Every active component's position, in SKU order."""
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
        " SELECT ca.id AS component_id, ca.sku, ca.name AS component_name,"
        "  ca.stock_total, ca.stock_damaged, ca.stock_lost, ca.stock_quarantined,"
        "  ca.stock_total - ca.stock_damaged - ca.stock_lost"
        "  - ca.stock_quarantined AS serviceable_on_hand,"
        "  ca.committed AS committed_demand, ca.available,"
        "  COALESCE(oo.qty, 0) AS on_order, ca.reorder_point,"
        "  ca.replacement_cost_cents,"
        "  b.supplier_id, b.supplier_name, b.unit_price_cents, b.lead_days,"
        "  b.minimum_order_quantity"
        " FROM component_availability ca"
        " LEFT JOIN on_order oo ON oo.component_id = ca.id"
        " LEFT JOIN best b ON b.component_id = ca.id AND b.rank = 1"
        " WHERE ca.status = 'active'"
        " ORDER BY ca.sku",
    )
    for row in rows:
        for key in _INT_KEYS:
            row[key] = int(row[key])
        for key in _OPTIONAL_INT_KEYS:
            row[key] = int(row[key]) if row[key] is not None else None
        row["position"] = row["available"] + row["on_order"]
    return rows
