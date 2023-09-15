"""Hire-purchase arrears notification generator.

Monthly chase: one reminder per agreement in arrears per calendar
month, deduped, honouring customer opt-outs and missing recipients
(counted, never silently dropped). Record only -- nothing sends.
"""

from __future__ import annotations

from datetime import date

from standfast.hire_purchase_reports import arrears_report
from standfast.money import format_money
from standfast.notification_generators import _customer_map, _queue_for_customer, _result
from standfast.settings import company_profile
from standfast.store import Database, Row
from standfast.validate import require_actor


def run_hp_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    arrears = arrears_report(db, as_of=as_of)
    month = as_of.isoformat()[:7]
    with db.transaction() as conn:
        customers = _customer_map(conn, {int(row["customer_id"]) for row in arrears})
        for row in arrears:
            customer = customers.get(int(row["customer_id"]))
            if customer is None:
                result["skipped_no_recipient"] += 1
                continue
            _queue_for_customer(
                conn,
                db,
                actor=actor,
                customer=customer,
                template_code="hp_arrears",
                variables={
                    "customer_name": row["customer_name"],
                    "agreement_reference": row["reference"],
                    "arrears": format_money(int(row["arrears_cents"])),
                    "overdue_instalments": row["overdue_instalments"],
                    "company_name": company,
                },
                dedupe_key=f"hp:{row['agreement_id']}:arrears:{month}",
                entity_type="hp_agreement",
                entity_id=int(row["agreement_id"]),
                due_on=as_of.isoformat(),
                result=result,
            )
    return result
