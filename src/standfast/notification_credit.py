"""Credit-watch and missing-tag notification generators.

Split from :mod:`standfast.notification_generators` at the credit
seam; the shared result/tally helpers live there and are imported
back, so every generator reports the same shape.
"""

from __future__ import annotations

from datetime import date

from standfast.credit import credit_watchlist
from standfast.money import format_money
from standfast.notification_generators import _result, _tally
from standfast.notifications import queue_notification
from standfast.settings import company_profile
from standfast.store import Database, Row
from standfast.tagged_reports import missing_tagged_units
from standfast.validate import require_actor


def run_credit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal credit-watch and missing-tag reminders.

    Watchlist reminders dedupe per customer per calendar month, so
    the monthly review queues once and a customer still on the list
    next month queues again. Missing tagged units dedupe per unit
    per hire expected-end, so extending the hire re-arms the chase.
    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    watchlist = credit_watchlist(db, as_of=as_of)
    missing = missing_tagged_units(db, as_of=as_of)
    if recipient is None:
        result["skipped_no_recipient"] += len(watchlist) + len(missing)
        return result
    month = as_of.isoformat()[:7]
    with db.transaction() as conn:
        for row in watchlist:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="credit_watchlist",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "customer_name": row["customer_name"],
                    "score": row["score"],
                    "band": row["band"],
                    "reasons": ", ".join(row["reasons"]),
                    "outstanding": format_money(int(row["outstanding_cents"])),
                    "recommended_limit": format_money(int(row["recommended_limit_cents"])),
                    "company_name": company,
                },
                dedupe_key=f"credit:{row['customer_id']}:watch:{month}",
                entity_type="customer",
                entity_id=int(row["customer_id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for unit in missing:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="tagged_missing",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "tag_code": unit["code"],
                    "sku": unit["sku"],
                    "hire_reference": unit["hire_reference"],
                    "expected_end_date": unit["expected_end_date"],
                    "company_name": company,
                },
                dedupe_key=(f"tagged:{unit['id']}:missing:{unit['expected_end_date']}"),
                entity_type="tagged_unit",
                entity_id=int(unit["id"]),
                due_on=str(unit["expected_end_date"]),
            )
            _tally(result, queued)
    return result
