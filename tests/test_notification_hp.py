"""HP arrears reminders: queue once per month, count skips."""

from __future__ import annotations

from datetime import date

from tests.test_hp_lifecycle import active

from standfast.catalogue import update_customer
from standfast.notification_hp import run_hp_reminders
from standfast.notification_templates import install_default_templates
from standfast.store import Database


def test_hp_reminders_queue_and_dedupe(db: Database) -> None:
    agreement = active(db)
    install_default_templates(db, actor="sam")
    # No email on the customer: counted as skipped, not queued.
    result = run_hp_reminders(db, actor="sam", as_of=date(2026, 3, 20))
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 1
    update_customer(
        db,
        actor="sam",
        customer_id=int(agreement["customer_id"]),
        email="acme@example.com",
    )
    result = run_hp_reminders(db, actor="sam", as_of=date(2026, 3, 20))
    assert result["queued"] == 1
    again = run_hp_reminders(db, actor="sam", as_of=date(2026, 3, 25))
    assert again["queued"] == 0
    assert again["already_queued"] == 1
    next_month = run_hp_reminders(db, actor="sam", as_of=date(2026, 4, 1))
    assert next_month["queued"] == 1
