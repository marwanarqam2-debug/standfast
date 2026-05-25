"""Experiment and dismantle reminder generators.

A running experiment past its window needs a segregated
conclusion, never an automatic one; an active dismantle plan
past its planned end needs its strike finished or replanned.
Both are internal, record-only reminders, deduped per ISO week.
"""

from __future__ import annotations

from datetime import date

from standfast.dismantle_reports import dismantle_recovery
from standfast.experiment_reports import experiment_due
from standfast.notification_generators import reminder_items, run_internal_reminders, week_key
from standfast.store import Database, Row


def run_experiment_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue due-for-conclusion experiment reminders."""
    items = reminder_items(
        experiment_due(db, as_of=as_of),
        template_code="experiment_due_conclusion",
        variables=(
            ("experiment_reference", "reference"),
            ("experiment_name", "name"),
            "ends_on",
            "days_overdue",
            "assigned_customers",
        ),
        dedupe_key=lambda row: f"experiment:due:{row['id']}:{week_key(as_of)}",
        entity_type="pricing_experiment",
        entity_id="id",
        due_on="ends_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_dismantle_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue overdue active dismantle-plan reminders."""
    rows = [
        row
        for row in dismantle_recovery(db, as_of=as_of)
        if row["status"] == "active" and str(row["planned_end"]) < as_of.isoformat()
    ]
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["planned_end"]))).days
    items = reminder_items(
        rows,
        template_code="dismantle_plan_overdue",
        variables=(
            ("plan_reference", "reference"),
            ("plan_name", "name"),
            "hire_reference",
            "customer_name",
            "planned_end",
            "days_overdue",
            "overdue_steps",
        ),
        dedupe_key=lambda row: f"dismantle:overdue:{row['plan_id']}:{week_key(as_of)}",
        entity_type="dismantle_plan",
        entity_id="plan_id",
        due_on="planned_end",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
