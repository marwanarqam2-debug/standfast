"""Hire extension reminder generator.

Pending requests need a segregated decision before the customer
is left guessing; expired pending requests need a fresh request,
not a late approval. Both are internal, record-only reminders,
deduped per ISO week so a scheduled run never duplicates them.
"""

from __future__ import annotations

from datetime import date

from standfast.extension_reports import extension_ageing
from standfast.money import format_money
from standfast.notification_generators import queue_internal_sets, week_key
from standfast.store import Database, Row

_VARIABLES = (
    ("extension_reference", "reference"),
    "hire_reference",
    "customer_name",
    "requested_by",
    "requested_end",
    "days_pending",
    ("extension_charge", lambda row: format_money(int(row["extension_charge_cents"]))),
)


def run_extension_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue pending and expired extension-request reminders."""
    rows = extension_ageing(db, as_of=as_of)
    pending = [row for row in rows if row["derived_status"] == "pending"]
    expired = [row for row in rows if row["derived_status"] == "expired"]
    return queue_internal_sets(
        db,
        actor=actor,
        as_of=as_of,
        sets=(
            {
                "rows": pending,
                "template_code": "extension_request_pending",
                "variables": _VARIABLES,
                "dedupe_key": lambda row: f"extension:pending:{row['id']}:{week_key(as_of)}",
                "entity_type": "hire_extension_request",
                "due_on": "requested_end",
            },
            {
                "rows": expired,
                "template_code": "extension_request_expired",
                "variables": _VARIABLES,
                "dedupe_key": lambda row: f"extension:expired:{row['id']}:{week_key(as_of)}",
                "entity_type": "hire_extension_request",
                "due_on": "expires_on",
            },
        ),
    )
