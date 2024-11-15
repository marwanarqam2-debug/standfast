"""Audit reminder generator: segregation findings, dormant actors.

Findings dedupe per record per calendar month, so the monthly
review queues once and a finding still open next month queues
again. Dormant actors dedupe per actor per month the same way.
"""

from __future__ import annotations

from datetime import date

from standfast.audit_analytics import dormant_report, segregation_report
from standfast.notification_generators import run_internal_reminders
from standfast.store import Database, Row


def run_audit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal segregation and dormant-actor reminders."""
    month = as_of.isoformat()[:7]
    items: list[Row] = [
        {
            "template_code": "segregation_finding",
            "variables": {
                "entity_type": finding["entity_type"],
                "entity_key": finding["entity_key"],
                "actor": finding["actor"],
                "first_action": finding["first_action"],
                "second_action": finding["second_action"],
                "reading": finding["reading"],
            },
            "dedupe_key": (
                f"audit:segregation:{finding['entity_type']}"
                f":{finding['entity_key']}:{finding['actor']}:{month}"
            ),
            "entity_type": str(finding["entity_type"]),
            "entity_id": int(finding["entity_id"]) if finding["entity_id"] else None,
            "due_on": as_of.isoformat(),
        }
        for finding in segregation_report(db)
    ]
    items += [
        {
            "template_code": "dormant_actor",
            "variables": {
                "actor": row["actor"],
                "last_seen": row["last_seen"],
                "mutations": row["mutations"],
            },
            "dedupe_key": f"audit:dormant:{row['actor']}:{month}",
            "entity_type": "actor",
            "entity_id": None,
            "due_on": as_of.isoformat(),
        }
        for row in dormant_report(db, as_of=as_of)["actors"]
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
