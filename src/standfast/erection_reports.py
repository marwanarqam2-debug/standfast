"""Erection reports: progress, delays, outstanding hold points."""

from __future__ import annotations

from datetime import date

from standfast.plan_steps import decorate_plan
from standfast.store import Database, Row, fetch_all


def progress_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Active/draft plans with exact progress and overdue counts."""
    effective = as_of or date.today()
    with db.read() as conn:
        plans = fetch_all(
            conn,
            "SELECT * FROM erection_plans WHERE status IN ('draft', 'active')"
            " ORDER BY planned_end, id",
        )
        report: list[Row] = []
        for plan in plans:
            steps = fetch_all(
                conn,
                "SELECT * FROM erection_steps WHERE plan_id = ? ORDER BY sequence",
                (plan["id"],),
            )
            decorated = decorate_plan(dict(plan), steps, as_of=effective)
            decorated.pop("steps")
            decorated["days_to_planned_end"] = (
                date.fromisoformat(str(plan["planned_end"])) - effective
            ).days
            report.append(decorated)
    return report


def delay_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Late-completed and currently overdue steps with reasons."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.*, p.reference AS plan_reference, p.name AS plan_name"
            " FROM erection_steps s JOIN erection_plans p ON p.id = s.plan_id"
            " WHERE (s.status = 'completed' AND s.actual_end > s.planned_end)"
            " OR (s.status IN ('pending', 'in_progress') AND s.planned_end < ?"
            "     AND p.status = 'active')"
            " ORDER BY s.planned_end, s.id",
            (effective.isoformat(),),
        )
    for row in rows:
        planned = date.fromisoformat(str(row["planned_end"]))
        if row["status"] == "completed":
            row["delay_days"] = (date.fromisoformat(str(row["actual_end"])) - planned).days
            row["state"] = "completed_late"
        else:
            row["delay_days"] = (effective - planned).days
            row["state"] = "overdue"
    return rows


def hold_points_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Outstanding hold points on active plans, soonest first."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.*, p.reference AS plan_reference, p.name AS plan_name"
            " FROM erection_steps s JOIN erection_plans p ON p.id = s.plan_id"
            " WHERE s.hold_point = 1 AND s.status IN ('pending', 'in_progress')"
            " AND p.status = 'active' ORDER BY s.planned_end, s.id",
        )
    for row in rows:
        row["days_remaining"] = (date.fromisoformat(str(row["planned_end"])) - effective).days
    return rows
