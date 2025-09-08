"""Metrics accounting/payroll/erection sections."""

from __future__ import annotations

from datetime import date

from standfast.accounts import install_standard_accounts
from standfast.analytics.metrics import collect_metrics
from standfast.journal import add_manual_entry
from standfast.payroll import create_pay_run
from standfast.store import Database
from test_erection_lifecycle import _active_plan
from test_payroll import MONDAY, approved_sheet


def test_metrics_round22_sections(db: Database, actor: str) -> None:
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
    report = collect_metrics(db, as_of=date(2026, 2, 5))
    assert report["accounting"]["journal_entries"] == 1
    # Sixteen standard accounts since waiver income/claims joined in v0.29.
    assert report["accounting"]["active_accounts"] == 16
    assert report["payroll"]["by_status"]["draft"] == 1
    assert report["payroll"]["unpaid_net_cents"] == 19_200
    assert report["erection"]["by_status"]["active"] == 1
    assert report["erection"]["outstanding_hold_points"] == 1
    assert report["erection"]["overdue_steps"] == 1
