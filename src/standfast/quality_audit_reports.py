"""Quality-audit trend and summary reports.

Rates are basis points over stated denominators, ``None`` when
the denominator is zero -- a closure rate over no findings
would be invented. Repeat categories are counted across audits
so a finding that keeps coming back is visible as a pattern,
not a series of one-offs.
"""

from __future__ import annotations

from datetime import date

from standfast.quality_audit_findings import overdue_actions
from standfast.quality_audits import (
    ACTION_STATUSES,
    AUDIT_STATUSES,
    FINDING_STATUSES,
    SEVERITIES,
)
from standfast.store import Database, Row, fetch_all


def _bp(numerator: int, denominator: int) -> int | None:
    return numerator * 10_000 // denominator if denominator else None


def audit_trend(db: Database, *, date_from: date, date_to: date) -> Row:
    """Findings by month and severity over a stated range."""
    with db.read() as conn:
        monthly = fetch_all(
            conn,
            "SELECT substr(a.scheduled_on, 1, 7) AS month, f.severity,"
            " COUNT(*) AS n FROM quality_audit_findings f"
            " JOIN quality_audits a ON a.id = f.audit_id"
            " WHERE a.scheduled_on BETWEEN ? AND ?"
            " GROUP BY month, f.severity ORDER BY month",
            (date_from.isoformat(), date_to.isoformat()),
        )
        categories = fetch_all(
            conn,
            "SELECT f.category, COUNT(*) AS findings,"
            " COUNT(DISTINCT f.audit_id) AS audits"
            " FROM quality_audit_findings f"
            " JOIN quality_audits a ON a.id = f.audit_id"
            " WHERE a.scheduled_on BETWEEN ? AND ?"
            " GROUP BY f.category ORDER BY findings DESC, f.category",
            (date_from.isoformat(), date_to.isoformat()),
        )
        audits = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM quality_audits WHERE scheduled_on BETWEEN ? AND ?",
            (date_from.isoformat(), date_to.isoformat()),
        )
    months: dict[str, Row] = {}
    for row in monthly:
        month = months.setdefault(
            str(row["month"]),
            {"month": row["month"], "total": 0, **{s: 0 for s in SEVERITIES}},
        )
        month[str(row["severity"])] = int(row["n"])
        month["total"] = int(month["total"]) + int(row["n"])
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "audit_count": int(audits[0]["n"]) if audits else 0,
        "finding_count": sum(int(m["total"]) for m in months.values()),
        "months": [months[key] for key in sorted(months)],
        "categories": [
            {
                "category": row["category"],
                "findings": int(row["findings"]),
                "audits": int(row["audits"]),
                "repeat": int(row["audits"]) > 1,
            }
            for row in categories
        ],
    }


def audit_summary(db: Database, *, as_of: date) -> Row:
    """Live position: audits, findings, actions, overdue work."""
    with db.read() as conn:
        audit_rows = fetch_all(
            conn, "SELECT status, COUNT(*) AS n FROM quality_audits GROUP BY status"
        )
        finding_rows = fetch_all(
            conn,
            "SELECT status, severity, COUNT(*) AS n"
            " FROM quality_audit_findings GROUP BY status, severity",
        )
        action_rows = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n FROM quality_corrective_actions GROUP BY status",
        )
        due = fetch_all(
            conn,
            "SELECT reference, title, due_on, auditor FROM quality_audits"
            " WHERE status IN ('scheduled', 'in_progress') AND due_on < ?"
            " ORDER BY due_on, id",
            (as_of.isoformat(),),
        )
    audits = {status: 0 for status in AUDIT_STATUSES}
    for row in audit_rows:
        audits[str(row["status"])] = int(row["n"])
    findings = {status: 0 for status in FINDING_STATUSES}
    by_severity = {severity: 0 for severity in SEVERITIES}
    open_critical = 0
    for row in finding_rows:
        findings[str(row["status"])] += int(row["n"])
        by_severity[str(row["severity"])] += int(row["n"])
        if row["severity"] == "critical" and row["status"] in ("open", "actioned"):
            open_critical += int(row["n"])
    actions = {status: 0 for status in ACTION_STATUSES}
    for row in action_rows:
        actions[str(row["status"])] = int(row["n"])
    settled_findings = findings["closed"] + findings["accepted"]
    total_findings = sum(findings.values())
    overdue = overdue_actions(db, as_of=as_of)
    return {
        "as_of": as_of.isoformat(),
        "audits_by_status": audits,
        "findings_by_status": findings,
        "findings_by_severity": by_severity,
        "open_critical_findings": open_critical,
        "actions_by_status": actions,
        "finding_closure_rate_bp": _bp(settled_findings, total_findings),
        "action_verification_rate_bp": _bp(
            actions["verified"], actions["verified"] + actions["completed"] + actions["open"]
        ),
        "overdue_action_count": len(overdue),
        "overdue_audits": [
            {
                **row,
                "days_overdue": (as_of - date.fromisoformat(str(row["due_on"]))).days,
            }
            for row in due
        ],
    }
