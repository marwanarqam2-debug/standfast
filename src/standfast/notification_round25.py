"""Reminder generators for portal packs and stale checklists.

Portal packs dedupe per pack per due date: a pack still due
tomorrow does not queue twice, and once generated its next due
date is a new key. Stale checklists (in progress over seven
days) dedupe per checklist per week. Recipient is the company
email setting; without one, reminders count as skipped.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.notification_generators import _queue_internal, _result
from standfast.portal_packs import due_packs
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor

STALE_CHECKLIST_DAYS = 7


def run_portal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    packs = due_packs(db, as_of=as_of)
    if recipient is None:
        result["skipped_no_recipient"] += len(packs)
        return result
    with db.transaction() as conn:
        for pack in packs:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code="portal_pack_due",
                variables={
                    "pack_reference": pack["reference"],
                    "pack_name": pack["name"],
                    "customer_name": pack["customer_name"],
                    "next_due_on": pack["next_due_on"],
                    "company_name": company,
                },
                dedupe_key=f"portal:due:{pack['id']}:{pack['next_due_on']}",
                entity_type="portal_pack",
                entity_id=int(pack["id"]),
                due_on=as_of.isoformat(),
                result=result,
            )
    return result


def run_checklist_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    cutoff = (as_of - timedelta(days=STALE_CHECKLIST_DAYS)).isoformat()
    with db.read() as conn:
        stale = fetch_all(
            conn,
            "SELECT ci.id, ci.reference, ci.started_on, ci.inspector,"
            " h.reference AS hire_reference FROM checklist_inspections ci"
            " JOIN hires h ON h.id = ci.hire_id"
            " WHERE ci.status = 'in_progress' AND ci.started_on <= ?"
            " ORDER BY ci.started_on, ci.id",
            (cutoff,),
        )
    if recipient is None:
        result["skipped_no_recipient"] += len(stale)
        return result
    week = as_of.isocalendar()
    week_key = f"{week.year}-W{week.week:02d}"
    with db.transaction() as conn:
        for row in stale:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code="checklist_stale",
                variables={
                    "checklist_reference": row["reference"],
                    "hire_reference": row["hire_reference"],
                    "inspector": row["inspector"],
                    "started_on": row["started_on"],
                    "company_name": company,
                },
                dedupe_key=f"checklist:stale:{row['id']}:{week_key}",
                entity_type="checklist_inspection",
                entity_id=int(row["id"]),
                due_on=as_of.isoformat(),
                result=result,
            )
    return result
