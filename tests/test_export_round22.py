"""Export includes journal, payroll and erection (107 entities)."""

from __future__ import annotations

from datetime import date

from standfast.accounts import install_standard_accounts
from standfast.data_export import export_json
from standfast.journal import add_manual_entry
from standfast.payroll import create_pay_run
from standfast.store import Database
from test_erection_lifecycle import _active_plan
from test_payroll import MONDAY, approved_sheet


def test_export_round22_entities(db: Database, actor: str) -> None:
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
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 107
    assert envelope["counts"]["journal_entries"] == 1
    assert envelope["counts"]["pay_runs"] == 1
    assert envelope["counts"]["erection_steps"] == 2
    assert envelope["entities"]["journal_entries"][0]["lines"]
    assert envelope["entities"]["pay_runs"][0]["lines"]
    assert envelope["entities"]["erection_plans"][0]["steps"]
