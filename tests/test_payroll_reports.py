"""Payroll YTD, deduction totals and unpaid ageing."""

from __future__ import annotations

from datetime import date

from standfast.deductions import add_deduction_rule
from standfast.payroll import create_pay_run
from standfast.payroll_lifecycle import approve_pay_run, pay_pay_run
from standfast.payroll_reports import (
    deduction_totals,
    pay_run_summary,
    unpaid_approved_report,
    ytd_report,
)
from standfast.store import Database
from test_payroll import MONDAY, approved_sheet


def test_reports_after_payment(db: Database) -> None:
    approved_sheet(db)
    add_deduction_rule(db, actor="sam", code="PENSION", name="Pension", kind="bp", rate_bp=500)
    assert len(unpaid_approved_report(db, as_of=date(2026, 1, 20))) == 1
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    assert unpaid_approved_report(db) == []
    assert ytd_report(db, year=2026) == []  # not paid yet
    approve_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    pay_pay_run(db, actor="jo", pay_run_id=int(run["id"]))
    ytd = ytd_report(db, year=2026)
    assert len(ytd) == 1
    assert ytd[0]["gross_cents"] == 19_200
    assert ytd[0]["deductions_cents"] == 960
    assert ytd[0]["net_cents"] == 18_240
    assert ytd_report(db, year=2025) == []
    totals = deduction_totals(db)
    assert totals == [{"code": "PENSION", "name": "Pension", "lines": 1, "amount_cents": 960}]
    summary = pay_run_summary(db)
    assert summary["by_status"][0]["status"] == "paid"
