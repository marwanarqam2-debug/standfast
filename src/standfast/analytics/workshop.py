"""Workshop analytics: the queue, turnaround, repair versus replace.

Rewritten when reporting consolidated into :mod:`standfast.analytics`:
ordering, ageing and verdict bands are computed in SQL, and the
median/range helpers are shared from :mod:`standfast.analytics.common`.
"""

from __future__ import annotations

from datetime import date

from standfast.analytics.common import median, require_range
from standfast.store import Database, Row, fetch_all
from standfast.workshop import PRIORITY_RANK


def repair_queue(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open repair orders in the order the workshop should take them.

    Urgent before high before normal before low; within a priority,
    oldest first. Awaiting-parts orders stay in the queue -- they are
    still owed -- with their status shown.
    """
    today = (as_of or date.today()).isoformat()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku, c.name AS component_name,"
            " CAST(julianday(?) - julianday(ro.raised_on) AS INTEGER) AS age_days"
            " FROM repair_orders ro JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('queued', 'in_progress', 'awaiting_parts')"
            " ORDER BY CASE ro.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1"
            "   WHEN 'normal' THEN 2 ELSE 3 END, ro.raised_on, ro.id",
            (today,),
        )
    for row in rows:
        row["age_days"] = int(row["age_days"])
        row["priority_rank"] = PRIORITY_RANK[str(row["priority"])]
    return rows


def _summarise(days: list[int], units: int, total_cost_cents: int) -> Row:
    return {
        "orders": len(days),
        "units": units,
        "average_days": round(sum(days) / len(days), 1) if days else None,
        "median_days": median(days),
        "fastest_days": min(days) if days else None,
        "slowest_days": max(days) if days else None,
        "total_cost_cents": total_cost_cents,
    }


def turnaround_report(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> Row:
    """How long finished repairs took, raised to completed, in days.

    Same-day completion is 0 days. Repaired and scrapped are separate
    -- a fast scrap is not a fast repair -- overall and per component.
    The optional window filters on completion date, inclusive.
    """
    if date_from is not None and date_to is not None:
        require_range(date_from, date_to)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.sku, ro.outcome, ro.quantity, ro.total_cost_cents,"
            " CAST(julianday(ro.completed_on) - julianday(ro.raised_on) AS INTEGER)"
            "   AS turnaround_days"
            " FROM repair_orders ro JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('completed', 'scrapped')"
            " AND (? IS NULL OR ro.completed_on >= ?)"
            " AND (? IS NULL OR ro.completed_on <= ?)"
            " ORDER BY c.sku, ro.outcome, turnaround_days",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )

    def group(selected: list[Row]) -> Row:
        return _summarise(
            [int(row["turnaround_days"]) for row in selected],
            sum(int(row["quantity"]) for row in selected),
            sum(int(row["total_cost_cents"]) for row in selected),
        )

    by_component: list[Row] = []
    for sku in sorted({str(row["sku"]) for row in rows}):
        for outcome in ("repaired", "scrapped"):
            selected = [r for r in rows if r["sku"] == sku and r["outcome"] == outcome]
            if selected:
                by_component.append({"sku": sku, "outcome": outcome, **group(selected)})
    return {
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "repaired": group([row for row in rows if row["outcome"] == "repaired"]),
        "scrapped": group([row for row in rows if row["outcome"] == "scrapped"]),
        "by_component": by_component,
    }


def repair_vs_replacement(
    db: Database, *, only_exceeds: bool = False, include_open: bool = True
) -> list[Row]:
    """What each repair cost against replacing the units outright.

    Cost per unit rounds half up to the cent. Bands: at/over
    replacement is ``exceeds_replacement``, 75%+ is ``marginal``,
    below is ``economic``; no replacement cost recorded is
    ``unknown`` -- the report refuses to invent a price. Open orders
    show cost so far. Worst ratio first.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.id AS repair_order_id, ro.reference, c.sku,"
            " c.name AS component_name, ro.status, ro.outcome, ro.quantity,"
            " ro.labour_cost_cents, ro.parts_cost_cents, ro.total_cost_cents,"
            " (2 * ro.total_cost_cents + ro.quantity) / (2 * ro.quantity)"
            "   AS cost_per_unit_cents,"
            " c.replacement_cost_cents,"
            " c.replacement_cost_cents * ro.quantity AS replacement_total_cents,"
            " CASE WHEN c.replacement_cost_cents * ro.quantity = 0 THEN NULL"
            "   ELSE ROUND(100.0 * ro.total_cost_cents"
            "     / (c.replacement_cost_cents * ro.quantity), 1) END AS ratio_percent,"
            " CASE WHEN c.replacement_cost_cents * ro.quantity = 0 THEN 'unknown'"
            "   WHEN ro.total_cost_cents >= c.replacement_cost_cents * ro.quantity"
            "     THEN 'exceeds_replacement'"
            "   WHEN 100.0 * ro.total_cost_cents"
            "     / (c.replacement_cost_cents * ro.quantity) >= 75.0 THEN 'marginal'"
            "   ELSE 'economic' END AS verdict"
            " FROM repair_orders ro JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('queued', 'in_progress', 'awaiting_parts',"
            "   'completed', 'scrapped')"
            " AND (? OR ro.status IN ('completed', 'scrapped'))"
            " AND (NOT ? OR ro.total_cost_cents >= c.replacement_cost_cents * ro.quantity"
            "   AND c.replacement_cost_cents > 0)"
            " ORDER BY ratio_percent IS NULL, ratio_percent DESC, ro.reference",
            (int(include_open), int(only_exceeds)),
        )
    for row in rows:
        for key in (
            "repair_order_id",
            "quantity",
            "labour_cost_cents",
            "parts_cost_cents",
            "total_cost_cents",
            "cost_per_unit_cents",
            "replacement_cost_cents",
            "replacement_total_cents",
        ):
            row[key] = int(row[key])
        if row["ratio_percent"] is not None:
            row["ratio_percent"] = float(row["ratio_percent"])
    return rows
