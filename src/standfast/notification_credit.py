"""Credit-watch and missing-tag notification generators.

Watchlist reminders dedupe per customer per calendar month, so
the monthly review queues once and a customer still on the list
next month queues again. Missing tagged units dedupe per unit
per hire expected-end, so extending the hire re-arms the chase.
"""

from __future__ import annotations

from datetime import date

from standfast.credit import credit_watchlist
from standfast.money import format_money
from standfast.notification_generators import queue_internal_sets
from standfast.store import Database, Row
from standfast.tagged_reports import missing_tagged_units


def run_credit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal credit-watch and missing-tag reminders."""
    month = as_of.isoformat()[:7]
    return queue_internal_sets(
        db,
        actor=actor,
        as_of=as_of,
        sets=(
            {
                "rows": credit_watchlist(db, as_of=as_of),
                "template_code": "credit_watchlist",
                "variables": (
                    "customer_name",
                    "score",
                    "band",
                    ("reasons", lambda row: ", ".join(row["reasons"])),
                    ("outstanding", lambda row: format_money(int(row["outstanding_cents"]))),
                    (
                        "recommended_limit",
                        lambda row: format_money(int(row["recommended_limit_cents"])),
                    ),
                ),
                "dedupe_key": lambda row: f"credit:{row['customer_id']}:watch:{month}",
                "entity_type": "customer",
                "entity_id": "customer_id",
            },
            {
                "rows": missing_tagged_units(db, as_of=as_of),
                "template_code": "tagged_missing",
                "variables": (
                    ("tag_code", "code"),
                    "sku",
                    "hire_reference",
                    "expected_end_date",
                ),
                "dedupe_key": lambda row: f"tagged:{row['id']}:missing:{row['expected_end_date']}",
                "entity_type": "tagged_unit",
                "due_on": "expected_end_date",
            },
        ),
    )
