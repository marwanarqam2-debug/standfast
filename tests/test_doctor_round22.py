"""Doctor journal/payroll/erection checks (59 checks)."""

from __future__ import annotations

from datetime import date

from standfast.accounts import install_standard_accounts
from standfast.doctor import doctor_report
from standfast.journal import add_manual_entry
from standfast.payroll import create_pay_run
from standfast.store import Database
from test_erection_lifecycle import _active_plan
from test_payroll import MONDAY, approved_sheet


def test_doctor_finance_checks_pass(db: Database, actor: str) -> None:
    install_standard_accounts(db, actor=actor)
    add_manual_entry(
        db,
        actor=actor,
        entry_date=date(2026, 1, 10),
        memo="Opening",
        lines=["1000:debit:500", "4000:credit:500"],
    )
    approved_sheet(db)
    create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    _active_plan(db)
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    names = {check["name"] for check in report["checks"]}
    assert {
        "journal_entries_balanced",
        "pay_run_totals_reconcile",
        "erection_weights_exact",
        "erection_hold_points_signed",
    } <= names
    finance = [
        c for c in report["checks"] if c["name"].startswith(("journal_", "pay_run_", "erection_"))
    ]
    assert all(c["status"] == "ok" for c in finance)
