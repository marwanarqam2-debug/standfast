"""Dismantle reports: recovery variance and plan summary.

Variance is recovered minus forecast, shortfall is issued minus
accounted; both are exact unit counts from the creation snapshot,
never percentages over unstated bases. The recovery rate is
basis points of issued units with the denominator beside it.
"""

from __future__ import annotations

from datetime import date

from standfast.dismantle import PLAN_STATUSES, list_plans
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all, status_counts


def dismantle_recovery(db: Database, *, as_of: date) -> list[Row]:
    """Per-plan recovery variance, worst shortfall first."""
    rows: list[Row] = []
    for plan in list_plans(db, as_of=as_of):
        if plan["status"] == "cancelled":
            continue
        recovery = plan["recovery"]
        rows.append(
            {
                "plan_id": plan["id"],
                "reference": plan["reference"],
                "name": plan["name"],
                "status": plan["status"],
                "hire_reference": plan["hire_reference"],
                "customer_name": plan["customer_name"],
                "planned_end": plan["planned_end"],
                "progress_bp": plan["progress_bp"],
                "overdue_steps": plan["overdue_steps"],
                **recovery,
                "recovery_rate_bp": basis_points(
                    int(recovery["recovered_quantity"]), int(recovery["issued_quantity"])
                ),
            }
        )
    return sorted(
        rows,
        key=lambda row: (
            -int(row["shortfall_quantity"]),
            str(row["planned_end"]),
            int(row["plan_id"]),
        ),
    )


def dismantle_summary(db: Database, *, as_of: date) -> Row:
    """Counts by status, overdue active plans, exact unit totals."""
    with db.read() as conn:
        counts = status_counts(conn, "dismantle_plans", PLAN_STATUSES)
        totals = fetch_all(
            conn,
            "SELECT"
            " (SELECT COUNT(*) FROM dismantle_plans"
            "   WHERE status = 'active' AND planned_end < ?) AS overdue_active,"
            " (SELECT COALESCE(SUM(issued_quantity), 0)"
            "   FROM dismantle_recovery_lines) AS issued_quantity,"
            " (SELECT COALESCE(SUM(forecast_quantity), 0)"
            "   FROM dismantle_recovery_lines) AS forecast_quantity,"
            " (SELECT COALESCE(SUM(recovered_quantity), 0)"
            "   FROM dismantle_recovery_lines) AS recovered_quantity,"
            " (SELECT COALESCE(SUM(damaged_quantity), 0)"
            "   FROM dismantle_recovery_lines) AS damaged_quantity,"
            " (SELECT COALESCE(SUM(lost_quantity), 0)"
            "   FROM dismantle_recovery_lines) AS lost_quantity",
            (as_of.isoformat(),),
        )[0]
    issued = int(totals["issued_quantity"])
    recovered = int(totals["recovered_quantity"])
    return {
        "as_of": as_of.isoformat(),
        "counts": counts,
        "overdue_active": int(totals["overdue_active"]),
        "issued_quantity": issued,
        "forecast_quantity": int(totals["forecast_quantity"]),
        "recovered_quantity": recovered,
        "damaged_quantity": int(totals["damaged_quantity"]),
        "lost_quantity": int(totals["lost_quantity"]),
        "variance_quantity": recovered - int(totals["forecast_quantity"]),
        "recovery_rate_bp": basis_points(recovered, issued),
    }
