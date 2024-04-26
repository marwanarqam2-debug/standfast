"""Migration 36 shape: pay run tables and balance CHECKs."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_migration_36_tables_exist(db: Database) -> None:
    with db.read() as conn:
        names = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {
        "deduction_rules",
        "pay_runs",
        "pay_run_lines",
        "pay_run_line_deductions",
        "pay_run_timesheets",
    } <= names


def test_pay_run_net_must_balance(db: Database) -> None:
    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO pay_runs (reference, period_start, period_end,"
            " pay_date, gross_cents, deductions_cents, net_cents,"
            " created_by, created_at) VALUES ('PAY-1', '2026-01-05',"
            " '2026-01-11', '2026-01-15', 1000, 100, 800, 'sam',"
            " '2026-01-01')"
        )
