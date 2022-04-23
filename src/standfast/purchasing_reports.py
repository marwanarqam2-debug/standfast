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
