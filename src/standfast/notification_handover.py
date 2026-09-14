"""Handover-expiry and supplier-review reminder generators.

Record-only; nothing is sent anywhere. Issued handover
certificates expiring inside seven days (or already expired)
and supplier reviews open more than thirty days are queued
once per ISO week, so a scheduled run never duplicates them.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.handover import handover_expiring, list_handovers
from standfast.notification_generators import queue_internal, week_key
from standfast.store import Database, Row
from standfast.supplier_performance import list_supplier_reviews


def run_handover_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue issued certificates expiring within seven days or expired."""
    rows = handover_expiring(db, as_of=as_of, within_days=7)
    seen = {int(row["id"]) for row in rows}
    rows.extend(
        row
        for row in list_handovers(db, status="issued", as_of=as_of)
        if int(row["days_to_expiry"]) < 0 and int(row["id"]) not in seen
    )
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="handover_expiring",
        variables=(
            ("handover_reference", "reference"),
            "hire_reference",
            "customer_name",
            "tag_kind",
            "expires_on",
            "days_to_expiry",
        ),
        dedupe_key=lambda row: f"handover:expiring:{row['id']}:{week_key(as_of)}",
        entity_type="handover_certificate",
        due_on="expires_on",
    )


def run_supplier_review_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue supplier reviews still open after thirty days."""
    cutoff = (as_of - timedelta(days=30)).isoformat()
    rows = [
        {**row, "days_open": (as_of - date.fromisoformat(str(row["opened_on"]))).days}
        for row in list_supplier_reviews(db, status="open")
        if str(row["opened_on"]) <= cutoff
    ]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="supplier_review_open",
        variables=(
            ("review_reference", "reference"),
            "supplier_name",
            "score_bp",
            "opened_on",
            "opened_by",
            "days_open",
        ),
        dedupe_key=lambda row: f"supplier-review:open:{row['id']}:{week_key(as_of)}",
        entity_type="supplier_review_case",
    )
