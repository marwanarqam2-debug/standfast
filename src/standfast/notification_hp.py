"""Hire-purchase arrears notification generator.

Monthly chase: one reminder per agreement in arrears per calendar
month, deduped, honouring customer opt-outs and missing recipients
(counted, never silently dropped). Record only -- nothing sends.
"""

from __future__ import annotations

from datetime import date

from standfast.hire_purchase_reports import arrears_report
from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_customer_reminders
from standfast.store import Database, Row


def run_hp_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    month = as_of.isoformat()[:7]
    items = reminder_items(
        arrears_report(db, as_of=as_of),
        template_code="hp_arrears",
        variables=(
            ("agreement_reference", "reference"),
            ("arrears", lambda row: format_money(int(row["arrears_cents"]))),
            "overdue_instalments",
        ),
        dedupe_key=lambda row: f"hp:{row['agreement_id']}:arrears:{month}",
        entity_type="hp_agreement",
        entity_id="agreement_id",
        due_on=lambda row: as_of.isoformat(),
        customer_id="customer_id",
    )
    return run_customer_reminders(db, actor=actor, as_of=as_of, items=items)
