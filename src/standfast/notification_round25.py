"""Reminder generators for portal packs and stale checklists.

Portal packs dedupe per pack per due date: a pack still due
tomorrow does not queue twice, and once generated its next due
date is a new key. Stale checklists (in progress over seven
days) dedupe per checklist per week.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.notification_generators import run_internal_reminders
from standfast.portal_packs import due_packs
from standfast.store import Database, Row, fetch_all

STALE_CHECKLIST_DAYS = 7


def run_portal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    items: list[Row] = [
        {
            "template_code": "portal_pack_due",
            "variables": {
                "pack_reference": pack["reference"],
                "pack_name": pack["name"],
                "customer_name": pack["customer_name"],
                "next_due_on": pack["next_due_on"],
            },
            "dedupe_key": f"portal:due:{pack['id']}:{pack['next_due_on']}",
            "entity_type": "portal_pack",
            "entity_id": int(pack["id"]),
            "due_on": as_of.isoformat(),
        }
        for pack in due_packs(db, as_of=as_of)
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_checklist_reminders(db: Database, *, actor: str, as_of: date) -> Row:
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
    week = as_of.isocalendar()
    week_key = f"{week.year}-W{week.week:02d}"
    items: list[Row] = [
        {
            "template_code": "checklist_stale",
            "variables": {
                "checklist_reference": row["reference"],
                "hire_reference": row["hire_reference"],
                "inspector": row["inspector"],
                "started_on": row["started_on"],
            },
            "dedupe_key": f"checklist:stale:{row['id']}:{week_key}",
            "entity_type": "checklist_inspection",
            "entity_id": int(row["id"]),
            "due_on": as_of.isoformat(),
        }
        for row in stale
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
