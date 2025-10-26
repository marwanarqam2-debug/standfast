"""Commercial reminder generators: disputes and waivers.

Record-only; nothing is sent anywhere.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row, fetch_all

DISPUTE_AGEING_STAGES_DAYS = (14, 30)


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
