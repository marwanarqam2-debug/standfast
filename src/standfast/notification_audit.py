"""Audit reminder generator: segregation findings, dormant actors.

Findings dedupe per record per calendar month, so the monthly
review queues once and a finding still open next month queues
again. Dormant actors dedupe per actor per month the same way.
"""

from __future__ import annotations

from datetime import date

from standfast.audit_analytics import dormant_report, segregation_report
from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row


def run_audit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal segregation and dormant-actor reminders."""
    month = as_of.isoformat()[:7]
    items = reminder_items(
        segregation_report(db),
        template_code="segregation_finding",
        variables=(
            "entity_type",
            "entity_key",
            "actor",
            "first_action",
            "second_action",
            "reading",
        ),
        dedupe_key=lambda row: (
            f"audit:segregation:{row['entity_type']}:{row['entity_key']}:{row['actor']}:{month}"
        ),
        entity_type=lambda row: str(row["entity_type"]),
        entity_id=lambda row: int(row["entity_id"]) if row["entity_id"] else None,
        due_on=lambda row: as_of.isoformat(),
    )
    items += reminder_items(
        dormant_report(db, as_of=as_of)["actors"],
        template_code="dormant_actor",
        variables=("actor", "last_seen", "mutations"),
        dedupe_key=lambda row: f"audit:dormant:{row['actor']}:{month}",
        entity_type="actor",
        entity_id=None,
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
