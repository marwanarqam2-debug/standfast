"""Renewal and customer-health reminder generators.

Record-only; nothing is sent anywhere. Open renewal cases due
inside thirty days (or already overdue) and customers on the
health watchlist are queued once per ISO week, so a scheduled
run never duplicates them.
"""

from __future__ import annotations

from datetime import date

from standfast.customer_health import health_watchlist
from standfast.notification_generators import queue_internal, week_key
from standfast.renewal_reports import renewal_ageing
from standfast.store import Database, Row


def run_renewal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue open renewal cases due within thirty days or overdue."""
    rows = [row for row in renewal_ageing(db, as_of=as_of) if int(row["days_to_due"]) <= 30]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="renewal_case_due",
        variables=(
            ("renewal_reference", "reference"),
            "policy_reference",
            "policy_kind",
            "policy_insurer",
            "due_on",
            "days_to_due",
            "quote_count",
        ),
        dedupe_key=lambda row: f"renewal:due:{row['id']}:{week_key(as_of)}",
        entity_type="insurance_renewal_case",
        due_on="due_on",
    )


def run_health_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue watchlist customers scoring below the stable band."""
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=health_watchlist(db, as_of=as_of),
        template_code="customer_health_watch",
        variables=(
            "customer_name",
            "score_bp",
            "band",
        ),
        dedupe_key=lambda row: f"health:watch:{row['customer_id']}:{week_key(as_of)}",
        entity_type="customer",
        entity_id="customer_id",
    )
