"""Workshop reports: the queue, turnaround, and repair versus replace."""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all
from standfast.workshop import PRIORITY_RANK


def repair_queue(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open repair orders in the order the workshop should take them.

    Urgent before high before normal before low; within a priority,
    oldest first. Age counts from the raised date. Awaiting-parts
    orders stay in the queue -- they are still owed -- with their
    status shown so nobody starts them twice.
    """
    today = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku, c.name AS component_name FROM repair_orders ro"
            " JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('queued', 'in_progress', 'awaiting_parts')",
        )
    for row in rows:
        row["age_days"] = (today - date.fromisoformat(str(row["raised_on"]))).days
        row["priority_rank"] = PRIORITY_RANK[str(row["priority"])]
    rows.sort(
        key=lambda row: (
            int(row["priority_rank"]),
            str(row["raised_on"]),
            int(row["id"]),
        )
    )
    return rows


def _median(values: list[int]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2


def turnaround_report(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> Row:
    """How long finished repairs took, raised to completed, in days.

    Same-day completion is 0 days. Repaired and scrapped are reported
    separately -- a fast scrap is not a fast repair -- with count,
    average, median, fastest and slowest, overall and per component.
    The optional window filters on completion date, inclusive.
    """
    from standfast.errors import ValidationError

    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"to date {date_to.isoformat()} is before from date {date_from.isoformat()}",
            code="date_range_invalid",
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku FROM repair_orders ro"
            " JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('completed', 'scrapped')"
            " AND (? IS NULL OR ro.completed_on >= ?)"
            " AND (? IS NULL OR ro.completed_on <= ?)"
            " ORDER BY ro.completed_on, ro.id",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
    for row in rows:
        row["turnaround_days"] = (
            date.fromisoformat(str(row["completed_on"])) - date.fromisoformat(str(row["raised_on"]))
        ).days

    def summarise(group: list[Row]) -> Row:
        days = [int(row["turnaround_days"]) for row in group]
        return {
            "orders": len(group),
            "units": sum(int(row["quantity"]) for row in group),
            "average_days": round(sum(days) / len(days), 1) if days else None,
            "median_days": _median(days) if days else None,
            "fastest_days": min(days) if days else None,
            "slowest_days": max(days) if days else None,
            "total_cost_cents": sum(int(row["total_cost_cents"]) for row in group),
        }

    by_component: list[Row] = []
    for sku in sorted({str(row["sku"]) for row in rows}):
        for outcome in ("repaired", "scrapped"):
            group = [row for row in rows if row["sku"] == sku and row["outcome"] == outcome]
            if group:
                by_component.append({"sku": sku, "outcome": outcome, **summarise(group)})
    return {
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "repaired": summarise([row for row in rows if row["outcome"] == "repaired"]),
        "scrapped": summarise([row for row in rows if row["outcome"] == "scrapped"]),
        "by_component": by_component,
    }


def repair_vs_replacement(
    db: Database, *, only_exceeds: bool = False, include_open: bool = True
) -> list[Row]:
    """What each repair cost against replacing the units outright.

    Cost per unit is the order total over its quantity, rounded half
    up to the cent. The verdict bands: at or over replacement cost is
    ``exceeds_replacement`` (scrap-and-replace would have been
    cheaper), 75% or more is ``marginal``, below that ``economic``.
    A component with no replacement cost recorded is ``unknown`` --
    the report refuses to invent a price. Open orders show cost so
    far, so an order heading over replacement can be stopped early.
    Worst ratio first.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku, c.name AS component_name, c.replacement_cost_cents"
            " FROM repair_orders ro JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('queued', 'in_progress', 'awaiting_parts',"
            " 'completed', 'scrapped')"
            " AND (? OR ro.status IN ('completed', 'scrapped'))"
            " ORDER BY ro.id",
            (int(include_open),),
        )
    result: list[Row] = []
    for row in rows:
        quantity = int(row["quantity"])
        total = int(row["total_cost_cents"])
        replacement_unit = int(row["replacement_cost_cents"])
        replacement_total = replacement_unit * quantity
        ratio = round(100.0 * total / replacement_total, 1) if replacement_total else None
        if ratio is None:
            verdict = "unknown"
        elif total >= replacement_total:
            verdict = "exceeds_replacement"
        elif ratio >= 75.0:
            verdict = "marginal"
        else:
            verdict = "economic"
        if only_exceeds and verdict != "exceeds_replacement":
            continue
        result.append(
            {
                "repair_order_id": int(row["id"]),
                "reference": row["reference"],
                "sku": row["sku"],
                "component_name": row["component_name"],
                "status": row["status"],
                "outcome": row["outcome"],
                "quantity": quantity,
                "labour_cost_cents": int(row["labour_cost_cents"]),
                "parts_cost_cents": int(row["parts_cost_cents"]),
                "total_cost_cents": total,
                "cost_per_unit_cents": (2 * total + quantity) // (2 * quantity),
                "replacement_cost_cents": replacement_unit,
                "replacement_total_cents": replacement_total,
                "ratio_percent": ratio,
                "verdict": verdict,
            }
        )
    result.sort(
        key=lambda row: (
            row["ratio_percent"] is None,
            -(float(row["ratio_percent"]) if row["ratio_percent"] is not None else 0.0),
            str(row["reference"]),
        )
    )
    return result
