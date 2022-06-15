"""Safety reports: expiring cards and incident rates.

The incident rate's denominator is crew-hours derived from completed
jobs in the period: each completed job contributes its diary duration
multiplied by its crew's currently active member count. That is an
approximation -- the diary records planned windows, not timesheets,
and crew membership is as it stands now -- so the report states the
denominator and its basis, and rates are ``None`` when no completed
job gives a denominator rather than a fabricated figure. Counts by
severity and month are always exact.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.certifications import CERT_SELECT, derived_status
from standfast.errors import ValidationError
from standfast.incidents import INCIDENT_SEVERITIES
from standfast.store import Database, Row, fetch_all, fetch_one


def expiring_certifications(
    db: Database, *, as_of: date | None = None, within_days: int = 90
) -> list[Row]:
    """Cards expired or expiring within the window, soonest first.

    Revoked cards are excluded: they need re-granting, not renewing,
    and appear in the certification list under their own status.
    """
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="int_negative")
    when = as_of or date.today()
    horizon = when + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            CERT_SELECT + " WHERE c.revoked_on IS NULL AND c.expires_on IS NOT NULL"
            " AND c.expires_on <= ? ORDER BY c.expires_on, m.name, t.code",
            (horizon.isoformat(),),
        )
    for row in rows:
        expires = date.fromisoformat(str(row["expires_on"]))
        row["days_remaining"] = (expires - when).days
        row["status"] = derived_status(row, as_of=when)
    return rows


def _crew_hours(conn: sqlite3.Connection, date_from: date, date_to: date) -> float:
    rows = fetch_all(
        conn,
        "SELECT j.start_time, j.end_time,"
        " (SELECT COUNT(*) FROM crew_members m"
        "  WHERE m.crew_id = j.crew_id AND m.active = 1) AS crew_size"
        " FROM jobs j WHERE j.status = 'completed' AND j.crew_id IS NOT NULL"
        " AND j.scheduled_date >= ? AND j.scheduled_date <= ?",
        (date_from.isoformat(), date_to.isoformat()),
    )
    total_minutes = 0
    for row in rows:
        start_h, start_m = (int(part) for part in str(row["start_time"]).split(":"))
        end_h, end_m = (int(part) for part in str(row["end_time"]).split(":"))
        total_minutes += ((end_h * 60 + end_m) - (start_h * 60 + start_m)) * int(row["crew_size"])
    return total_minutes / 60.0


def incident_rate_report(db: Database, *, date_from: date, date_to: date) -> Row:
    """Counts by severity/month and rates per 100,000 crew-hours."""
    if date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    with db.read() as conn:
        incidents = fetch_all(
            conn,
            "SELECT occurred_on, severity, lost_time, lost_days FROM incidents"
            " WHERE occurred_on >= ? AND occurred_on <= ? ORDER BY occurred_on",
            (date_from.isoformat(), date_to.isoformat()),
        )
        crew_hours = _crew_hours(conn, date_from, date_to)
        open_actions = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM corrective_actions WHERE status = 'open' AND due_on < ?",
            (date_to.isoformat(),),
        )
    by_severity = {severity: 0 for severity in INCIDENT_SEVERITIES}
    by_month: dict[str, Row] = {}
    lost_time_incidents = 0
    lost_days = 0
    for incident in incidents:
        by_severity[str(incident["severity"])] += 1
        month = str(incident["occurred_on"])[:7]
        bucket = by_month.setdefault(month, {"month": month, "total": 0, "lost_time": 0})
        bucket["total"] += 1
        if incident["lost_time"]:
            lost_time_incidents += 1
            bucket["lost_time"] += 1
        lost_days += int(incident["lost_days"])
    total = len(incidents)

    def rate(count: int) -> float | None:
        if crew_hours <= 0:
            return None
        return round(count / crew_hours * 100_000, 2)

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_incidents": total,
        "by_severity": by_severity,
        "by_month": [by_month[month] for month in sorted(by_month)],
        "lost_time_incidents": lost_time_incidents,
        "lost_days": lost_days,
        "crew_hours": round(crew_hours, 2),
        "denominator": (
            "crew-hours from completed jobs in the period (diary duration "
            "x currently active crew members); planned windows, not "
            "timesheets"
            if crew_hours > 0
            else "no completed jobs with a crew in the period, so no "
            "crew-hours denominator exists and rates are not computed"
        ),
        "all_incidents_per_100k_crew_hours": rate(total),
        "lost_time_per_100k_crew_hours": rate(lost_time_incidents),
        "overdue_corrective_actions": int(open_actions["n"]) if open_actions else 0,
    }
