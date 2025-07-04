"""Reminder generators for overdue corrective actions and stale
onboarding cases. Record-only; nothing is sent anywhere."""

from __future__ import annotations

from datetime import date

from standfast.notification_generators import run_internal_reminders
from standfast.onboarding import onboarding_summary
from standfast.quality_audit_findings import overdue_actions
from standfast.store import Database, Row


def run_corrective_action_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    items: list[Row] = [
        {
            "template_code": "corrective_action_overdue",
            "variables": {
                "finding_reference": row["finding_reference"],
                "audit_reference": row["audit_reference"],
                "severity": row["severity"],
                "owner": row["owner"],
                "due_on": row["due_on"],
                "days_overdue": row["days_overdue"],
            },
            "dedupe_key": f"quality:action-overdue:{row['id']}:{row['due_on']}",
            "entity_type": "quality_audit",
            "entity_id": int(row["audit_id"]),
            "due_on": row["due_on"],
        }
        for row in overdue_actions(db, as_of=as_of)
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_onboarding_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    summary = onboarding_summary(db, as_of=as_of)
    items: list[Row] = [
        {
            "template_code": "onboarding_stale",
            "variables": {
                "case_reference": row["reference"],
                "company_name": row["company_name"],
                "opened_on": row["opened_on"],
                "age_days": row["age_days"],
            },
            "dedupe_key": f"onboarding:stale:{row['reference']}:{row['opened_on']}",
            "entity_type": "onboarding_case",
            "entity_id": int(row["id"]),
            "due_on": as_of.isoformat(),
        }
        for row in summary["live_cases"]
        if int(row["age_days"]) >= 14
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
