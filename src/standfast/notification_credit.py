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
from standfast.notification_generators import run_internal_reminders
from standfast.store import Database, Row
from standfast.tagged_reports import missing_tagged_units


def run_credit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal credit-watch and missing-tag reminders."""
    month = as_of.isoformat()[:7]
    items: list[Row] = [
        {
            "template_code": "credit_watchlist",
            "variables": {
                "customer_name": row["customer_name"],
                "score": row["score"],
                "band": row["band"],
                "reasons": ", ".join(row["reasons"]),
                "outstanding": format_money(int(row["outstanding_cents"])),
                "recommended_limit": format_money(int(row["recommended_limit_cents"])),
            },
            "dedupe_key": f"credit:{row['customer_id']}:watch:{month}",
            "entity_type": "customer",
            "entity_id": int(row["customer_id"]),
            "due_on": as_of.isoformat(),
        }
        for row in credit_watchlist(db, as_of=as_of)
    ]
    items += [
        {
            "template_code": "tagged_missing",
            "variables": {
                "tag_code": unit["code"],
                "sku": unit["sku"],
                "hire_reference": unit["hire_reference"],
                "expected_end_date": unit["expected_end_date"],
            },
            "dedupe_key": f"tagged:{unit['id']}:missing:{unit['expected_end_date']}",
            "entity_type": "tagged_unit",
            "entity_id": int(unit["id"]),
            "due_on": str(unit["expected_end_date"]),
        }
        for unit in missing_tagged_units(db, as_of=as_of)
    ]
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
