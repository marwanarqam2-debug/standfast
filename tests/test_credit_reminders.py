"""Credit-watch and missing-tag notification generators."""

from __future__ import annotations

from datetime import date

from tests.test_credit import _customer, _invoice

from standfast.catalogue import create_customer
from standfast.notification_generators import run_credit_reminders
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database


def test_credit_reminders_idempotent(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00", limit=10000)
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=9500,
    )
    # No company email: counted as skipped, never queued to nowhere.
    result = run_credit_reminders(db, actor=actor, as_of=date(2027, 1, 30))
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 1
    set_setting(db, actor=actor, key="company.email", value="ops@example.com")
    result = run_credit_reminders(db, actor=actor, as_of=date(2027, 1, 30))
    assert result["queued"] == 1
    again = run_credit_reminders(db, actor=actor, as_of=date(2027, 1, 31))
    assert again["queued"] == 0
    assert again["already_queued"] == 1
    next_month = run_credit_reminders(db, actor=actor, as_of=date(2027, 2, 1))
    assert next_month["queued"] == 1
    create_customer(db, actor=actor, name="Quiet")
