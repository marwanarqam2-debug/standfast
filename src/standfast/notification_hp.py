"""Hire-purchase arrears notification generator.

Monthly chase: one reminder per agreement in arrears per calendar
month, deduped, honouring customer opt-outs and missing recipients
(counted, never silently dropped). Record only -- nothing sends.
"""

from __future__ import annotations

from datetime import date

from standfast.hire_purchase_reports import arrears_report
from standfast.money import format_money
from standfast.notification_generators import run_customer_reminders
from standfast.store import Database, Row


def run_hp_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    month = as_of.isoformat()[:7]
    items: list[Row] = [
        {
            "customer_id": int(row["customer_id"]),
            "template_code": "hp_arrears",
            "variables": {
                "agreement_reference": row["reference"],
                "arrears": format_money(int(row["arrears_cents"])),
                "overdue_instalments": row["overdue_instalments"],
            },
            "dedupe_key": f"hp:{row['agreement_id']}:arrears:{month}",
            "entity_type": "hp_agreement",
            "entity_id": int(row["agreement_id"]),
            "due_on": as_of.isoformat(),
        }
        for row in arrears_report(db, as_of=as_of)
    ]
    return run_customer_reminders(db, actor=actor, as_of=as_of, items=items)
