"""Journal period locking, segregation and blocked derivation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.accounts import install_standard_accounts
from standfast.catalogue import create_customer
from standfast.errors import StateError, ValidationError
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.journal import add_manual_entry
from standfast.journal_derive import derive_journal
from standfast.journal_periods import list_periods, lock_period, unlock_period
from standfast.store import Database


def test_lock_unlock_segregation(db: Database) -> None:
    locked = lock_period(db, actor="sam", period_month="2026-01", reason="Month end")
    assert locked["status"] == "locked"
    with pytest.raises(StateError):
        lock_period(db, actor="jo", period_month="2026-01", reason="Again")
    with pytest.raises(StateError) as exc:
        unlock_period(db, actor="sam", period_month="2026-01", reason="Oops")
    assert exc.value.code == "journal_period_unlock_segregation"
    unlocked = unlock_period(db, actor="jo", period_month="2026-01", reason="Correction")
    assert unlocked["status"] == "open"
    assert unlocked["unlocked_by"] == "jo"
    with pytest.raises(ValidationError):
        lock_period(db, actor="sam", period_month="2026-13", reason="Bad")


def test_manual_entry_into_locked_period_refused(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    lock_period(db, actor="sam", period_month="2026-01", reason="Month end")
    with pytest.raises(StateError) as exc:
        add_manual_entry(
            db,
            actor="sam",
            entry_date=date(2026, 1, 15),
            memo="Late",
            lines=["1000:debit:100", "4000:credit:100"],
        )
    assert exc.value.code == "journal_period_locked"
    entry = add_manual_entry(
        db,
        actor="sam",
        entry_date=date(2026, 2, 1),
        memo="February",
        lines=["1000:debit:100", "4000:credit:100"],
    )
    assert entry["entry_date"] == "2026-02-01"
    periods = {row["period_month"]: row for row in list_periods(db)}
    assert periods["2026-01"]["status"] == "locked"
    assert periods["2026-02"] == {
        "period_month": "2026-02",
        "status": "open",
        "entries": 1,
    }


def test_derivation_blocked_by_locked_period(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    customer = create_customer(db, actor="sam", name="Acme")
    invoice = create_invoice(db, actor="sam", customer_id=int(customer["id"]))
    add_invoice_line(
        db,
        actor="sam",
        invoice_id=int(invoice["id"]),
        kind="manual",
        description="Hire",
        quantity=1,
        unit_price_cents=10_000,
    )
    issue_invoice(db, actor="sam", invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 10))
    lock_period(db, actor="sam", period_month="2026-01", reason="Month end")
    result = derive_journal(db, actor="sam")
    assert result["posted_total"] == 0
    assert len(result["blocked"]) == 1
    assert result["blocked"][0]["period_month"] == "2026-01"
    unlock_period(db, actor="jo", period_month="2026-01", reason="Late invoice")
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"invoice": 1}
