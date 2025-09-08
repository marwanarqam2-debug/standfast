"""Reminder generators for red tags, capacity overflow, dispute ageing.

Red tags dedupe per tag per week: a scaffold still red next week
is reminded again, but not twice in one week. Capacity overflow
reminds on draft plans whose stored lines project overflow,
deduped per plan per week. Dispute ageing reminds at 14 and 30
days open, deduped per dispute per stage. All record-only.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row, fetch_all

DISPUTE_AGEING_STAGES_DAYS = (14, 30)


def _week_key(as_of: date) -> str:
    week = as_of.isocalendar()
    return f"{week.year}-W{week.week:02d}"


def run_tag_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        red = fetch_all(
            conn,
            "SELECT t.id, t.reference, t.label, t.current_reason,"
            " h.reference AS hire_reference FROM scaffold_tags t"
            " JOIN hires h ON h.id = t.hire_id"
            " WHERE t.status = 'active' AND t.current_kind = 'red' ORDER BY t.id",
        )
    items = reminder_items(
        red,
        template_code="tag_red",
        variables=(
            ("tag_reference", "reference"),
            ("tag_label", "label"),
            "hire_reference",
            ("reason", "current_reason"),
        ),
        dedupe_key=lambda row: f"tag:red:{row['id']}:{_week_key(as_of)}",
        entity_type="scaffold_tag",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_capacity_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        plans = fetch_all(
            conn,
            "SELECT p.id, p.reference, p.name,"
            " SUM(l.overflow_units) AS overflow_units"
            " FROM capacity_plans p"
            " JOIN capacity_plan_lines l ON l.plan_id = p.id"
            " WHERE p.status = 'draft' GROUP BY p.id"
            " HAVING SUM(l.overflow_units) > 0 ORDER BY p.id",
        )
    items = reminder_items(
        plans,
        template_code="capacity_overflow",
        variables=(("plan_reference", "reference"), ("plan_name", "name"), "overflow_units"),
        dedupe_key=lambda row: f"capacity:overflow:{row['id']}:{_week_key(as_of)}",
        entity_type="capacity_plan",
        due_on=lambda row: as_of.isoformat(),
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_dispute_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    cutoff = (as_of - timedelta(days=DISPUTE_AGEING_STAGES_DAYS[0])).isoformat()
    with db.read() as conn:
        disputes = fetch_all(
            conn,
            "SELECT d.id, d.reference, d.amount_cents, d.opened_on,"
            " c.name AS customer_name FROM disputes d"
            " JOIN customers c ON c.id = d.customer_id"
            " WHERE d.status IN ('open', 'under_review') AND d.opened_on <= ?"
            " ORDER BY d.opened_on, d.id",
            (cutoff,),
        )
    items: list[Row] = []
    for row in disputes:
        age = (as_of - date.fromisoformat(str(row["opened_on"]))).days
        for stage in DISPUTE_AGEING_STAGES_DAYS:
            if age < stage:
                continue
            items += reminder_items(
                [{**row, "age_days": age, "stage": stage}],
                template_code="dispute_ageing",
                variables=(
                    ("dispute_reference", "reference"),
                    "customer_name",
                    ("amount", lambda r: format_money(int(r["amount_cents"]))),
                    "opened_on",
                    "age_days",
                ),
                dedupe_key=lambda r: f"dispute:ageing:{r['id']}:{r['stage']}",
                entity_type="dispute",
                due_on=lambda r: as_of.isoformat(),
            )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
