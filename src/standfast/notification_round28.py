"""Reminder generators for overdue corrective actions and stale
onboarding cases. Record-only; nothing is sent anywhere."""

from __future__ import annotations

from datetime import date

from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.onboarding import onboarding_summary
from standfast.quality_audit_findings import overdue_actions
from standfast.store import Database, Row


def run_corrective_action_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    items = reminder_items(
        overdue_actions(db, as_of=as_of),
        template_code="corrective_action_overdue",
        variables=(
            "finding_reference",
            "audit_reference",
            "severity",
            "owner",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"quality:action-overdue:{row['id']}:{row['due_on']}",
        entity_type="quality_audit",
        entity_id="audit_id",
        due_on="due_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_onboarding_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    summary = onboarding_summary(db, as_of=as_of)
    items = reminder_items(
        [row for row in summary["live_cases"] if int(row["age_days"]) >= 14],
        template_code="onboarding_stale",
        variables=(
            ("case_reference", "reference"),
            "company_name",
            "opened_on",
            "age_days",
        ),
        dedupe_key=lambda row: f"onboarding:stale:{row['reference']}:{row['opened_on']}",
        entity_type="onboarding_case",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
