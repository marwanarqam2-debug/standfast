"""Tender deadline reminders: stages, overdue, idempotency, skips."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.notification_generators import run_tender_reminders
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database
from standfast.tenders import create_tender, submit_tender, withdraw_tender


def test_tender_reminders_stages_overdue_and_idempotency(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Tower A",
        deadline_date=date(2026, 5, 1),
    )
    install_default_templates(db, actor=actor)
    # No company email yet: counted, not queued.
    skipped = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 20))
    assert skipped["queued"] == 0 and skipped["skipped_no_recipient"] == 1
    set_setting(db, actor=actor, key="company.email", value="ops@example.com")
    early = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 1))
    assert early["queued"] == 0
    # 11 days out: only the 14-day stage.
    result = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 20))
    assert result["queued"] == 1
    again = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 20))
    assert again["queued"] == 0 and again["already_queued"] == 1
    # 1 day out: 7- and 1-day stages queue, 14 already done.
    final = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 30))
    assert final["queued"] == 2
    # Past deadline while still open: one overdue reminder, once.
    overdue = run_tender_reminders(db, actor=actor, as_of=date(2026, 5, 3))
    assert overdue["queued"] == 1
    assert run_tender_reminders(db, actor=actor, as_of=date(2026, 5, 4))["queued"] == 0
    # Withdrawn tenders stop reminding.
    withdraw_tender(db, actor=actor, tender_id=tender["id"])
    assert run_tender_reminders(db, actor=actor, as_of=date(2026, 5, 5))["queued"] == 0


def test_submitted_tender_still_reminds(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Tower B",
        deadline_date=date(2026, 5, 1),
    )
    submit_tender(db, actor=actor, tender_id=tender["id"], submitted_on=date(2026, 4, 25))
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.com")
    result = run_tender_reminders(db, actor=actor, as_of=date(2026, 4, 28))
    assert result["queued"] == 2  # 14- and 7-day stages at 3 days out
