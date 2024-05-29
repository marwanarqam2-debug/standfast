"""Pay run approve/pay/cancel and journal derivation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.accounts import install_standard_accounts
from standfast.deductions import add_deduction_rule
from standfast.errors import StateError
from standfast.journal_derive import derive_journal
from standfast.payroll import create_pay_run
from standfast.payroll_lifecycle import approve_pay_run, cancel_pay_run, pay_pay_run
from standfast.store import Database
from standfast.timesheets import list_timesheets
from test_payroll import MONDAY, approved_sheet


def _run(db: Database) -> int:
    approved_sheet(db)
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    return int(run["id"])


def test_approve_segregated_then_pay_marks_timesheets(db: Database) -> None:
    run_id = _run(db)
    with pytest.raises(StateError):
        pay_pay_run(db, actor="jo", pay_run_id=run_id)
    with pytest.raises(StateError) as exc:
        approve_pay_run(db, actor="sam", pay_run_id=run_id)
    assert exc.value.code == "pay_run_approve_segregation"
    approved = approve_pay_run(db, actor="jo", pay_run_id=run_id)
    assert approved["status"] == "approved"
    paid = pay_pay_run(
        db, actor="jo", pay_run_id=run_id, method="bank_transfer", reference="BACS-1"
    )
    assert paid["status"] == "paid"
    assert paid["payment_reference"] == "BACS-1"
    assert [s["status"] for s in list_timesheets(db)] == ["paid"]
    with pytest.raises(StateError):
        cancel_pay_run(db, actor="jo", pay_run_id=run_id, reason="Too late")


def test_cancel_frees_timesheets(db: Database) -> None:
    run_id = _run(db)
    cancelled = cancel_pay_run(db, actor="sam", pay_run_id=run_id, reason="Wrong period")
    assert cancelled["status"] == "cancelled"
    assert cancelled["lines"][0]["timesheet_ids"] == []
    again = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    assert again["status"] == "draft"


def test_paid_run_derives_journal(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    approved_sheet(db)
    add_deduction_rule(db, actor="sam", code="PENSION", name="Pension", kind="bp", rate_bp=500)
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    approve_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    assert derive_journal(db, actor="sam")["posted_total"] == 0
    pay_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"pay_run": 1}
