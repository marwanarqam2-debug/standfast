"""Pricing experiment reports: due conclusions and the summary.

A running experiment past its end date is due a conclusion --
named here and by the reminder generator, never auto-concluded:
the decision is a segregated human act. Rates are basis points
with denominators beside them, ``null`` over no base.
"""

from __future__ import annotations

from datetime import date

from standfast.experiments import EXPERIMENT_STATUSES, list_experiments
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all, status_counts


def experiment_due(db: Database, *, as_of: date) -> list[Row]:
    """Running experiments whose window has ended, oldest end first."""
    rows = [
        row
        for row in list_experiments(db, status="running")
        if str(row["ends_on"]) < as_of.isoformat()
    ]
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["ends_on"]))).days
    return sorted(rows, key=lambda row: (str(row["ends_on"]), int(row["id"])))


def experiment_summary(db: Database, *, as_of: date) -> Row:
    """Counts by status, adoption rate, applied customers, revenue."""
    with db.read() as conn:
        counts = status_counts(conn, "pricing_experiments", EXPERIMENT_STATUSES)
        totals = fetch_all(
            conn,
            "SELECT"
            " (SELECT COALESCE(SUM(applied_customer_count), 0)"
            "   FROM pricing_experiments WHERE status = 'applied')"
            "   AS applied_customers,"
            " (SELECT COUNT(*) FROM pricing_experiment_assignments) AS assignments,"
            " (SELECT COUNT(*) FROM pricing_experiment_outcomes) AS outcomes,"
            " (SELECT COALESCE(SUM(revenue_cents), 0)"
            "   FROM pricing_experiment_outcomes WHERE arm = 'variant')"
            "   AS variant_revenue_cents,"
            " (SELECT COALESCE(SUM(revenue_cents), 0)"
            "   FROM pricing_experiment_outcomes WHERE arm = 'control')"
            "   AS control_revenue_cents,"
            " (SELECT COUNT(*) FROM pricing_experiments"
            "   WHERE status IN ('concluded', 'applied') AND decision = 'adopt')"
            "   AS adopted",
        )[0]
    decided = counts["concluded"] + counts["applied"]
    return {
        "as_of": as_of.isoformat(),
        "counts": counts,
        "due_for_conclusion": len(experiment_due(db, as_of=as_of)),
        "decided": decided,
        "adopted": int(totals["adopted"]),
        "adoption_rate_bp": basis_points(int(totals["adopted"]), decided),
        "applied_customers": int(totals["applied_customers"]),
        "assignments": int(totals["assignments"]),
        "outcomes": int(totals["outcomes"]),
        "variant_revenue_cents": int(totals["variant_revenue_cents"]),
        "control_revenue_cents": int(totals["control_revenue_cents"]),
    }
