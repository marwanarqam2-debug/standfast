"""Reminder generators for late phases, exhausted waivers, failed
load checks. Record-only; nothing is sent anywhere.

Late phases dedupe per phase per week, exhausted aggregate cover
per waiver per month, and a failed load check queues once ever --
re-running the generator never re-queues the same failure.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row, fetch_all


def _week_key(as_of: date) -> str:
    week = as_of.isocalendar()
    return f"{week.year}-W{week.week:02d}"


def run_programme_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        late = fetch_all(
            conn,
            "SELECT ph.id, ph.name, ph.planned_end_on, ph.programme_id,"
            " p.reference AS programme_reference,"
            " CAST(julianday(?) - julianday(ph.planned_end_on) AS INTEGER)"
            "   AS days_late"
            " FROM programme_phases ph JOIN programmes p ON p.id = ph.programme_id"
            " WHERE p.status IN ('draft', 'active')"
            " AND ph.status IN ('planned', 'in_progress')"
            " AND ph.planned_end_on < ? ORDER BY ph.planned_end_on, ph.id",
            (as_of.isoformat(), as_of.isoformat()),
        )
    items = reminder_items(
        late,
        template_code="programme_phase_late",
        variables=(
            "programme_reference",
            ("phase_name", "name"),
            "planned_end_on",
            "days_late",
        ),
        dedupe_key=lambda row: f"programme:phase-late:{row['id']}:{_week_key(as_of)}",
        entity_type="programme",
        entity_id="programme_id",
        due_on="planned_end_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_waiver_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    month = as_of.isoformat()[:7]
    with db.read() as conn:
        exhausted = fetch_all(
            conn,
            "SELECT w.id, w.reference, w.aggregate_cap_cents,"
            " h.reference AS hire_reference,"
            " COALESCE(SUM(c.offset_cents), 0) AS offset_total_cents"
            " FROM hire_waivers w JOIN hires h ON h.id = w.hire_id"
            " LEFT JOIN waiver_claims c ON c.hire_waiver_id = w.id"
            " WHERE w.status = 'active' AND w.aggregate_cap_cents IS NOT NULL"
            " GROUP BY w.id"
            " HAVING COALESCE(SUM(c.offset_cents), 0) >= w.aggregate_cap_cents"
            " ORDER BY w.id",
        )
    items = reminder_items(
        exhausted,
        template_code="waiver_aggregate_exhausted",
        variables=(
            ("waiver_reference", "reference"),
            "hire_reference",
            ("aggregate_cap", lambda row: format_money(int(row["aggregate_cap_cents"]))),
            ("offset_total", lambda row: format_money(int(row["offset_total_cents"]))),
        ),
        dedupe_key=lambda row: f"waiver:exhausted:{row['id']}:{month}",
        entity_type="hire_waiver",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_load_check_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    since = (as_of - timedelta(days=6)).isoformat()
    with db.read() as conn:
        failed = fetch_all(
            conn,
            "SELECT id, reference, title, checked_on FROM load_checks"
            " WHERE overall_pass = 0 AND checked_on BETWEEN ? AND ?"
            " ORDER BY checked_on, id",
            (since, as_of.isoformat()),
        )
    items = reminder_items(
        failed,
        template_code="load_check_failed",
        variables=(
            ("check_reference", "reference"),
            "title",
            "checked_on",
        ),
        dedupe_key=lambda row: f"loadcheck:failed:{row['id']}",
        entity_type="load_check",
        due_on="checked_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
