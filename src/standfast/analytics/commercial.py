"""Commercial analytics: profitability, quote funnel, overdue, stock value.

Same rules as the rest of :mod:`standfast.analytics`: explicit date
ranges, set-based SQL, integer cents, stated denominators, empty
months filled with zeros.
"""

from __future__ import annotations

import calendar
from datetime import date

from standfast.analytics.common import basis_points, month_label, month_starts, require_range
from standfast.store import Database, Row, fetch_all


def component_profitability(db: Database, *, date_from: date, date_to: date) -> Row:
    """Hire revenue versus repair cost, per component.

    Revenue is issued invoice lines attributed through their hire
    line (hire, damage and loss kinds, ex-tax). Repair cost is
    completed/scrapped repair orders' total cost by completion date.
    ``margin_cents`` is revenue minus repair cost -- it is not profit
    (no labour-to-erect, transport or overhead), and the report says
    so by naming it margin over repair only.
    """
    require_range(date_from, date_to)
    bounds = (date_from.isoformat(), date_to.isoformat())
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "WITH revenue AS ("
            " SELECT hl.component_id,"
            "  SUM(CASE WHEN il.kind = 'hire' THEN il.amount_cents ELSE 0 END) AS hire_cents,"
            "  SUM(CASE WHEN il.kind IN ('damage', 'loss')"
            "    THEN il.amount_cents ELSE 0 END) AS damage_loss_cents,"
            "  SUM(il.amount_cents) AS revenue_cents"
            " FROM invoice_lines il JOIN invoices i ON i.id = il.invoice_id"
            " JOIN hire_lines hl ON hl.id = il.hire_line_id"
            " WHERE i.status = 'issued' AND i.issued_on BETWEEN ? AND ?"
            " GROUP BY hl.component_id),"
            " repairs AS ("
            " SELECT component_id, COUNT(*) AS repair_orders, SUM(quantity) AS repair_units,"
            "  SUM(total_cost_cents) AS repair_cost_cents,"
            "  SUM(CASE WHEN status = 'scrapped' THEN quantity ELSE 0 END) AS scrapped_units"
            " FROM repair_orders"
            " WHERE status IN ('completed', 'scrapped')"
            "   AND completed_on BETWEEN ? AND ? GROUP BY component_id)"
            " SELECT c.sku, c.name AS component_name, c.category,"
            "  c.stock_total, c.stock_damaged, c.stock_lost,"
            "  (c.stock_total - c.stock_damaged - c.stock_lost)"
            "    * c.replacement_cost_cents AS serviceable_value_cents,"
            "  COALESCE(r.hire_cents, 0) AS hire_cents,"
            "  COALESCE(r.damage_loss_cents, 0) AS damage_loss_cents,"
            "  COALESCE(r.revenue_cents, 0) AS revenue_cents,"
            "  COALESCE(w.repair_orders, 0) AS repair_orders,"
            "  COALESCE(w.repair_units, 0) AS repair_units,"
            "  COALESCE(w.scrapped_units, 0) AS scrapped_units,"
            "  COALESCE(w.repair_cost_cents, 0) AS repair_cost_cents"
            " FROM components c"
            " LEFT JOIN revenue r ON r.component_id = c.id"
            " LEFT JOIN repairs w ON w.component_id = c.id"
            " WHERE c.status = 'active'"
            " ORDER BY COALESCE(r.revenue_cents, 0) - COALESCE(w.repair_cost_cents, 0) DESC,"
            "  c.sku",
            bounds + bounds,
        )
    components = []
    for row in rows:
        revenue = int(row["revenue_cents"])
        repair = int(row["repair_cost_cents"])
        components.append(
            {
                "sku": row["sku"],
                "component_name": row["component_name"],
                "category": row["category"],
                "stock_total": int(row["stock_total"]),
                "stock_damaged": int(row["stock_damaged"]),
                "stock_lost": int(row["stock_lost"]),
                "serviceable_value_cents": int(row["serviceable_value_cents"]),
                "hire_cents": int(row["hire_cents"]),
                "damage_loss_cents": int(row["damage_loss_cents"]),
                "revenue_cents": revenue,
                "repair_orders": int(row["repair_orders"]),
                "repair_units": int(row["repair_units"]),
                "scrapped_units": int(row["scrapped_units"]),
                "repair_cost_cents": repair,
                "margin_over_repair_cents": revenue - repair,
                "repair_cost_basis_points": basis_points(repair, revenue),
            }
        )
    return {
        "date_from": bounds[0],
        "date_to": bounds[1],
        "components": components,
        "revenue_cents": sum(c["revenue_cents"] for c in components),
        "repair_cost_cents": sum(c["repair_cost_cents"] for c in components),
        "margin_over_repair_cents": sum(c["margin_over_repair_cents"] for c in components),
    }


def quote_funnel_by_month(db: Database, *, date_from: date, date_to: date) -> Row:
    """Quote outcomes by the month the quote was sent (its cohort).

    A quote counts as accepted if it was ever accepted (converted
    quotes were accepted first), so acceptance and conversion are
    cumulative funnel stages, while rejected/expired/open are the
    cohort's current resting states.
    """
    require_range(date_from, date_to)
    bounds = (date_from.isoformat(), date_to.isoformat())
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT substr(sent_on, 1, 7) AS month, COUNT(*) AS sent,"
            " SUM(CASE WHEN accepted_on IS NOT NULL THEN 1 ELSE 0 END) AS accepted,"
            " SUM(CASE WHEN status = 'converted' THEN 1 ELSE 0 END) AS converted,"
            " SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) AS rejected,"
            " SUM(CASE WHEN status = 'expired' THEN 1 ELSE 0 END) AS expired,"
            " SUM(CASE WHEN status IN ('sent', 'accepted') THEN 1 ELSE 0 END) AS open,"
            " SUM(subtotal_cents) AS quoted_cents,"
            " SUM(CASE WHEN status = 'converted' THEN subtotal_cents ELSE 0 END)"
            "   AS converted_cents"
            " FROM quotes WHERE sent_on BETWEEN ? AND ? GROUP BY month ORDER BY month",
            bounds,
        )
    by_month = {str(row["month"]): row for row in rows}
    months = []
    for start in month_starts(date_from, date_to):
        label = month_label(start)
        row = by_month.get(label, {})
        sent = int(row.get("sent") or 0)
        months.append(
            {
                "month": label,
                "sent": sent,
                "accepted": int(row.get("accepted") or 0),
                "converted": int(row.get("converted") or 0),
                "rejected": int(row.get("rejected") or 0),
                "expired": int(row.get("expired") or 0),
                "open": int(row.get("open") or 0),
                "quoted_cents": int(row.get("quoted_cents") or 0),
                "converted_cents": int(row.get("converted_cents") or 0),
                "acceptance_basis_points": basis_points(int(row.get("accepted") or 0), sent),
                "conversion_basis_points": basis_points(int(row.get("converted") or 0), sent),
            }
        )
    return {"date_from": bounds[0], "date_to": bounds[1], "months": months}


def _month_ends(date_from: date, date_to: date) -> list[date]:
    ends = []
    for start in month_starts(date_from, date_to):
        last = calendar.monthrange(start.year, start.month)[1]
        ends.append(min(date(start.year, start.month, last), date_to))
    return ends


def overdue_trends(db: Database, *, date_from: date, date_to: date) -> Row:
    """Overdue hires and invoices as they stood at each month end.

    An invoice is overdue at month end if it was issued by then, due
    before then, and still had a positive balance after payments and
    credits dated by then. A hire is overdue if it occupied units at
    month end past its expected end date. History is derived from
    dated records, never from today's status alone.
    """
    require_range(date_from, date_to)
    months = []
    with db.read() as conn:
        for month_end in _month_ends(date_from, date_to):
            stamp = month_end.isoformat()
            rows = fetch_all(
                conn,
                "SELECT"
                " (SELECT COUNT(DISTINCT h.id) FROM hires h"
                "   WHERE h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
                "   AND h.start_date <= ? AND h.expected_end_date < ?"
                "   AND COALESCE(h.actual_end_date, '9999-12-31') > ?) AS overdue_hires,"
                " (SELECT COALESCE(SUM(hl.quantity), 0) FROM hire_lines hl"
                "   JOIN hires h ON h.id = hl.hire_id"
                "   WHERE h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
                "   AND h.start_date <= ? AND h.expected_end_date < ?"
                "   AND COALESCE(h.actual_end_date, '9999-12-31') > ?)"
                "   AS overdue_hire_units,"
                " (SELECT COUNT(*) FROM ("
                "    SELECT i.total_cents"
                "     - (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
                "        WHERE p.invoice_id = i.id AND p.paid_on <= ?)"
                "     - (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
                "        WHERE cn.invoice_id = i.id AND cn.issued_on <= ?) AS balance"
                "    FROM invoices i WHERE i.status = 'issued'"
                "      AND i.issued_on <= ? AND i.due_on < ?) WHERE balance > 0)"
                "   AS overdue_invoices,"
                " (SELECT COALESCE(SUM(balance), 0) FROM ("
                "    SELECT i.total_cents"
                "     - (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
                "        WHERE p.invoice_id = i.id AND p.paid_on <= ?)"
                "     - (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
                "        WHERE cn.invoice_id = i.id AND cn.issued_on <= ?) AS balance"
                "    FROM invoices i WHERE i.status = 'issued'"
                "      AND i.issued_on <= ? AND i.due_on < ?) WHERE balance > 0)"
                "   AS overdue_balance_cents",
                (stamp,) * 14,
            )
            row = rows[0]
            months.append(
                {
                    "month": month_label(month_end),
                    "as_of": stamp,
                    "overdue_hires": int(row["overdue_hires"]),
                    "overdue_hire_units": int(row["overdue_hire_units"]),
                    "overdue_invoices": int(row["overdue_invoices"]),
                    "overdue_balance_cents": int(row["overdue_balance_cents"]),
                }
            )
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "months": months,
    }


def stock_value_report(db: Database) -> Row:
    """Stock at replacement cost, by pool and by location.

    Located value is shelved quantities times replacement cost.
    ``unlocated`` is the reconciliation expectation minus located
    (see analytics.yard), valued the same way, so located +
    unlocated + on-hire + lost reconciles to owned value.
    """
    with db.read() as conn:
        locations = fetch_all(
            conn,
            "SELECT y.name AS yard_name, l.code AS location_code, l.kind AS location_kind,"
            " cl.condition_pool, SUM(cl.quantity) AS quantity,"
            " SUM(cl.quantity * c.replacement_cost_cents) AS value_cents"
            " FROM component_locations cl"
            " JOIN components c ON c.id = cl.component_id"
            " JOIN yard_locations l ON l.id = cl.location_id"
            " JOIN yards y ON y.id = l.yard_id"
            " WHERE cl.quantity > 0"
            " GROUP BY l.id, cl.condition_pool ORDER BY y.name, l.code, cl.condition_pool",
        )
        pools = fetch_all(
            conn,
            "SELECT"
            " SUM(stock_total * replacement_cost_cents) AS owned_value_cents,"
            " SUM((stock_total - stock_damaged - stock_lost)"
            "   * replacement_cost_cents) AS serviceable_value_cents,"
            " SUM(stock_damaged * replacement_cost_cents) AS damaged_value_cents,"
            " SUM(stock_lost * replacement_cost_cents) AS lost_value_cents,"
            " (SELECT COALESCE(SUM(hl.quantity * c2.replacement_cost_cents), 0)"
            "   FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
            "   JOIN components c2 ON c2.id = hl.component_id"
            "   WHERE h.status = 'on_hire') AS on_hire_value_cents"
            " FROM components WHERE status = 'active'",
        )
    pool = pools[0]
    located_by_pool: dict[str, dict[str, int]] = {}
    for row in locations:
        bucket = located_by_pool.setdefault(
            str(row["condition_pool"]), {"quantity": 0, "value_cents": 0}
        )
        bucket["quantity"] += int(row["quantity"])
        bucket["value_cents"] += int(row["value_cents"])
    located_serviceable = located_by_pool.get("serviceable", {"value_cents": 0})["value_cents"]
    located_damaged = located_by_pool.get("damaged", {"value_cents": 0})["value_cents"]
    return {
        "unlocated_serviceable_value_cents": int(pool["serviceable_value_cents"] or 0)
        - int(pool["on_hire_value_cents"] or 0)
        - located_serviceable,
        "unlocated_damaged_value_cents": int(pool["damaged_value_cents"] or 0) - located_damaged,
        "owned_value_cents": int(pool["owned_value_cents"] or 0),
        "serviceable_value_cents": int(pool["serviceable_value_cents"] or 0),
        "damaged_value_cents": int(pool["damaged_value_cents"] or 0),
        "lost_value_cents": int(pool["lost_value_cents"] or 0),
        "on_hire_value_cents": int(pool["on_hire_value_cents"] or 0),
        "located": [
            {"condition_pool": name, **located_by_pool.get(name, {"quantity": 0, "value_cents": 0})}
            for name in ("serviceable", "damaged")
        ],
        "locations": [
            {
                "yard_name": row["yard_name"],
                "location_code": row["location_code"],
                "location_kind": row["location_kind"],
                "condition_pool": row["condition_pool"],
                "quantity": int(row["quantity"]),
                "value_cents": int(row["value_cents"]),
            }
            for row in locations
        ],
    }
