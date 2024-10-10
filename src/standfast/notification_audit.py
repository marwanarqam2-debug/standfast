"""Audit reminder generator: segregation findings, dormant actors.

Findings dedupe per record per calendar month, so the monthly
review queues once and a finding still open next month queues
again. Dormant actors dedupe per actor per month the same way.
Recipient is the company email setting; without one, reminders
are counted as skipped, never queued to nowhere.
"""

from __future__ import annotations

from datetime import date

from standfast.audit_analytics import dormant_report, segregation_report
from standfast.notification_generators import _queue_internal, _result
from standfast.settings import company_profile
from standfast.store import Database, Row
from standfast.validate import require_actor


def run_audit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal segregation and dormant-actor reminders."""
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    findings = segregation_report(db)
    dormant = dormant_report(db, as_of=as_of)["actors"]
    if recipient is None:
        result["skipped_no_recipient"] += len(findings) + len(dormant)
        return result
    month = as_of.isoformat()[:7]
    with db.transaction() as conn:
        for finding in findings:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code="segregation_finding",
                variables={
                    "entity_type": finding["entity_type"],
                    "entity_key": finding["entity_key"],
                    "actor": finding["actor"],
                    "first_action": finding["first_action"],
                    "second_action": finding["second_action"],
                    "reading": finding["reading"],
                    "company_name": company,
                },
                dedupe_key=(
                    f"audit:segregation:{finding['entity_type']}"
                    f":{finding['entity_key']}:{finding['actor']}:{month}"
                ),
                entity_type=str(finding["entity_type"]),
                entity_id=int(finding["entity_id"]) if finding["entity_id"] else None,
                due_on=as_of.isoformat(),
                result=result,
            )
        for row in dormant:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code="dormant_actor",
                variables={
                    "actor": row["actor"],
                    "last_seen": row["last_seen"],
                    "mutations": row["mutations"],
                    "company_name": company,
                },
                dedupe_key=f"audit:dormant:{row['actor']}:{month}",
                entity_type="actor",
                entity_id=None,
                due_on=as_of.isoformat(),
                result=result,
            )
    return result
