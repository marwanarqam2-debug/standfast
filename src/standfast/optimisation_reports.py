"""Optimisation reports: where the capital goes, who is exposed."""

from __future__ import annotations

from standfast.optimisation import get_run
from standfast.store import Database, Row, fetch_all


def capital_by_supplier(db: Database, run_id: int) -> Row:
    """Reorder capital grouped by supplier, unplaced lines named."""
    run = get_run(db, run_id)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.id AS supplier_id, s.name AS supplier_name,"
            " COUNT(*) AS lines, SUM(l.reorder_quantity) AS units,"
            " SUM(l.capital_cents) AS capital_cents"
            " FROM optimisation_lines l"
            " LEFT JOIN suppliers s ON s.id = l.supplier_id"
            " WHERE l.run_id = ? AND l.reorder_quantity > 0"
            " GROUP BY s.id, s.name ORDER BY capital_cents DESC",
            (run_id,),
        )
    return {
        "run_id": run_id,
        "reference": run["reference"],
        "total_capital_cents": run["total_capital_cents"],
        "suppliers": rows,
    }


def exposed_lines(db: Database, run_id: int) -> Row:
    """Lines whose position is below safety stock alone.

    These are the components one bad week empties: even ignoring
    cycle demand, the yard holds less than the variability cover
    the chosen service level asks for.
    """
    run = get_run(db, run_id)
    exposed = [line for line in run["lines"] if int(line["position"]) < int(line["safety_stock"])]
    return {
        "run_id": run_id,
        "reference": run["reference"],
        "service_level_bp": run["service_level_bp"],
        "exposed": exposed,
        "exposed_count": len(exposed),
    }


def run_summary(db: Database, run_id: int) -> Row:
    run = get_run(db, run_id)
    lines: list[Row] = run["lines"]
    return {
        "run_id": run_id,
        "reference": run["reference"],
        "status": run["status"],
        "as_of": run["as_of"],
        "service_level_bp": run["service_level_bp"],
        "components": len(lines),
        "reorder_lines": sum(1 for line in lines if int(line["reorder_quantity"]) > 0),
        "reorder_units": sum(int(line["reorder_quantity"]) for line in lines),
        "total_capital_cents": run["total_capital_cents"],
        "supplier_priced_capital_cents": sum(
            int(line["capital_cents"]) for line in lines if line["cost_source"] == "supplier"
        ),
        "replacement_priced_capital_cents": sum(
            int(line["capital_cents"]) for line in lines if line["cost_source"] == "replacement"
        ),
        "assumptions": run["assumptions"],
    }
