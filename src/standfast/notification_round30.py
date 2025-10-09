"""Reminder generators for overdue investigations and undecided
recommendations. Record-only; nothing is sent anywhere.

Both dedupe per record per week, so re-running within the week
never re-queues, and a still-overdue item resurfaces next week
rather than being forgotten after one reminder.
"""

from __future__ import annotations

from datetime import date

from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row, fetch_all


def _week_key(as_of: date) -> str:
    week = as_of.isocalendar()
    return f"{week.year}-W{week.week:02d}"


def run_investigation_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        overdue = fetch_all(
            conn,
            "SELECT v.id, v.reference, v.title, v.lead_investigator, v.due_on,"
            " i.reference AS incident_reference,"
            " CAST(julianday(?) - julianday(v.due_on) AS INTEGER) AS days_overdue"
            " FROM incident_investigations v JOIN incidents i ON i.id = v.incident_id"
            " WHERE v.status IN ('open', 'concluded') AND v.due_on < ?"
            " ORDER BY v.due_on, v.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
        undecided = fetch_all(
            conn,
            "SELECT r.id, r.description, r.owner, r.due_on, r.priority,"
            " v.id AS investigation_id, v.reference AS investigation_reference,"
            " CAST(julianday(?) - julianday(r.due_on) AS INTEGER) AS days_overdue"
            " FROM investigation_recommendations r"
            " JOIN incident_investigations v ON v.id = r.investigation_id"
            " WHERE r.status = 'open' AND r.due_on < ?"
            " ORDER BY r.due_on, r.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
    items = reminder_items(
        overdue,
        template_code="investigation_overdue",
        variables=(
            ("investigation_reference", "reference"),
            "incident_reference",
            "title",
            "lead_investigator",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"investigation:overdue:{row['id']}:{_week_key(as_of)}",
        entity_type="incident_investigation",
        due_on="due_on",
    ) + reminder_items(
        undecided,
        template_code="recommendation_undecided",
        variables=(
            "investigation_reference",
            "description",
            "owner",
            "priority",
            "due_on",
            "days_overdue",
        ),
        dedupe_key=lambda row: f"recommendation:undecided:{row['id']}:{_week_key(as_of)}",
        entity_type="incident_investigation",
        entity_id="investigation_id",
        due_on="due_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
