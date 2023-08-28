"""Hire-purchase report arithmetic."""

from __future__ import annotations

from datetime import date

from tests.test_hp_lifecycle import active

from standfast.hire_purchase_reports import (
    arrears_report,
    customer_exposure,
    due_report,
    portfolio_report,
)
from standfast.store import Database


def test_reports(db: Database) -> None:
    agreement = active(db)
    as_of = date(2026, 3, 20)
    arrears = arrears_report(db, as_of=as_of)
    assert len(arrears) == 1
    assert arrears[0]["reference"] == agreement["reference"]
    assert arrears[0]["overdue_instalments"] == 2
    assert arrears[0]["ageing_bucket"] == "31-60"
    portfolio = portfolio_report(db, as_of=as_of)
    assert portfolio["live_agreements"] == 1
    assert portfolio["outstanding_principal_cents"] == 100_000
    assert portfolio["arrears_cents"] == arrears[0]["arrears_cents"]
    assert portfolio["deposits_held_cents"] == 10_000
    exposure = customer_exposure(db, as_of=as_of)
    assert exposure[0]["outstanding_principal_cents"] == 100_000
    due = due_report(db, as_of=date(2026, 1, 20), within_days=30)
    assert len(due) == 1 and due[0]["due_on"] == "2026-02-15"
    assert arrears_report(db, as_of=date(2026, 1, 20)) == []
