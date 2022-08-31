"""Safety analytics: expiring cards and incident rates.

Rewritten set-based when reporting consolidated into
:mod:`standfast.analytics`: severity/month counts and crew-hours are
SQL aggregates instead of Python loops over every incident and job.

The incident rate's denominator is crew-hours from completed jobs in
the period (diary duration x currently active crew members). That is
an approximation -- planned windows, not timesheets -- so the report
states the denominator and its basis, and rates are ``None`` when no
completed job gives a denominator. Counts are always exact.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.analytics.common import require_range
from standfast.certifications import CERT_SELECT, derived_status
from standfast.errors import ValidationError
from standfast.incidents import INCIDENT_SEVERITIES
from standfast.store import Database, Row, fetch_all, fetch_one


def expiring_certifications(
    db: Database, *, as_of: date | None = None, within_days: int = 90
) -> list[Row]:
    """Cards expired or expiring within the window, soonest first.

    Revoked cards are excluded: they need re-granting, not renewing.
    """
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="int_negative")
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            CERT_SELECT + " WHERE c.revoked_on IS NULL AND c.expires_on IS NOT NULL"
            " AND c.expires_on <= ? ORDER BY c.expires_on, m.name, t.code",
            ((when + timedelta(days=within_days)).isoformat(),),
        )
    for row in rows:
        row["days_remaining"] = (date.fromisoformat(str(row["expires_on"])) - when).days
        row["status"] = derived_status(row, as_of=when)
    return rows


def incident_rate_report(db: Database, *, date_from: date, date_to: date) -> Row:
    """Counts by severity/month and rates per 100,000 crew-hours."""
    require_range(date_from, date_to)
    bounds = (date_from.isoformat(), date_to.isoformat())
    with db.read() as conn:
        totals = fetch_one(
            conn,
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(lost_time), 0) AS lost_time_incidents,"
            " COALESCE(SUM(lost_days), 0) AS lost_days"
            " FROM incidents WHERE occurred_on BETWEEN ? AND ?",
            bounds,
        )
        severity_rows = fetch_all(
            conn,
            "SELECT severity, COUNT(*) AS n FROM incidents"
            " WHERE occurred_on BETWEEN ? AND ? GROUP BY severity",
            bounds,
        )
        month_rows = fetch_all(
            conn,
            "SELECT substr(occurred_on, 1, 7) AS month, COUNT(*) AS total,"
            " COALESCE(SUM(lost_time), 0) AS lost_time FROM incidents"
            " WHERE occurred_on BETWEEN ? AND ? GROUP BY month ORDER BY month",
            bounds,
        )
        hours = fetch_one(
            conn,
            "SELECT COALESCE(SUM("
            "  ((CAST(substr(j.end_time, 1, 2) AS INTEGER) * 60"
            "    + CAST(substr(j.end_time, 4, 2) AS INTEGER))"
            "   - (CAST(substr(j.start_time, 1, 2) AS INTEGER) * 60"
            "    + CAST(substr(j.start_time, 4, 2) AS INTEGER)))"
            "  * (SELECT COUNT(*) FROM crew_members m"
            "     WHERE m.crew_id = j.crew_id AND m.active = 1)), 0) AS crew_minutes"
            " FROM jobs j WHERE j.status = 'completed' AND j.crew_id IS NOT NULL"
            " AND j.scheduled_date BETWEEN ? AND ?",
            bounds,
        )
        actions = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM corrective_actions WHERE status = 'open' AND due_on < ?",
            (date_to.isoformat(),),
        )
    assert totals is not None and hours is not None and actions is not None
    crew_hours = int(hours["crew_minutes"]) / 60.0
    by_severity = {severity: 0 for severity in INCIDENT_SEVERITIES}
    for row in severity_rows:
        by_severity[str(row["severity"])] = int(row["n"])
    total = int(totals["total"])
    lost_time = int(totals["lost_time_incidents"])

    def rate(count: int) -> float | None:
        return round(count / crew_hours * 100_000, 2) if crew_hours > 0 else None

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_incidents": total,
        "by_severity": by_severity,
        "by_month": [
            {"month": row["month"], "total": int(row["total"]), "lost_time": int(row["lost_time"])}
            for row in month_rows
        ],
        "lost_time_incidents": lost_time,
        "lost_days": int(totals["lost_days"]),
        "crew_hours": round(crew_hours, 2),
        "denominator": (
            "crew-hours from completed jobs in the period (diary duration "
            "x currently active crew members); planned windows, not timesheets"
            if crew_hours > 0
            else "no completed jobs with a crew in the period, so no "
            "crew-hours denominator exists and rates are not computed"
        ),
        "all_incidents_per_100k_crew_hours": rate(total),
        "lost_time_per_100k_crew_hours": rate(lost_time),
        "overdue_corrective_actions": int(actions["n"]),
    }
