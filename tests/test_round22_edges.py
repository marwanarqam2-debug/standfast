"""Round 22 edges: migration upgrade, hold-point inspection, caps."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from standfast.accounts import install_standard_accounts
from standfast.deductions import add_deduction_rule
from standfast.erection_lifecycle import complete_step, start_step
from standfast.errors import StandfastError, ValidationError
from standfast.journal import add_manual_entry
from standfast.journal_periods import lock_period, unlock_period
from standfast.migrations import MIGRATIONS
from standfast.payroll import create_pay_run
from standfast.store import Database
from test_erection_lifecycle import _active_plan
from test_payroll import MONDAY, approved_sheet


def test_upgrade_v34_to_v37(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 34:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as read_conn:
        tables = {
            r[0] for r in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {
        "chart_of_accounts",
        "journal_entries",
        "journal_lines",
        "journal_periods",
        "deduction_rules",
        "pay_runs",
        "pay_run_lines",
        "erection_plans",
        "erection_steps",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_manual_entry_into_locked_period_refused(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    lock_period(db, actor="sam", period_month="2026-01", reason="Closed")
    with pytest.raises(StandfastError):
        add_manual_entry(
            db,
            actor="sam",
            entry_date=date(2026, 1, 15),
            memo="Late",
            lines=["1000:debit:100", "4000:credit:100"],
        )
    with pytest.raises(StandfastError):
        unlock_period(db, actor="sam", period_month="2026-01", reason="Mine")
    unlock_period(db, actor="jo", period_month="2026-01", reason="Correction")
    entry = add_manual_entry(
        db,
        actor="sam",
        entry_date=date(2026, 1, 15),
        memo="Late",
        lines=["1000:debit:100", "4000:credit:100"],
    )
    assert entry["total_cents"] == 100


def test_deduction_cap_applies_in_pay_run(db: Database) -> None:
    approved_sheet(db)
    add_deduction_rule(
        db,
        actor="sam",
        code="LEVY",
        name="Levy",
        kind="bp",
        rate_bp=5000,
        cap_cents=1_000,
    )
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    assert run["deductions_cents"] == 1_000
    assert run["net_cents"] == 19_200 - 1_000


def test_hold_point_unknown_inspection_refused(db: Database) -> None:
    _plan_id, (first, second) = _active_plan(db)
    start_step(db, actor="sam", step_id=first, as_of=date(2026, 2, 2))
    complete_step(db, actor="sam", step_id=first, as_of=date(2026, 2, 3))
    start_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 4))
    with pytest.raises(ValidationError):
        complete_step(
            db,
            actor="sam",
            step_id=second,
            as_of=date(2026, 2, 9),
            inspection_id=999,
        )
