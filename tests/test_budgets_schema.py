"""Migration 21: budgets upgrade a v20 database, constraints hold."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_21_upgrades_v20_and_preserves_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:20]:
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

    database = Database(path)
    assert database.initialise() >= 21
    assert database.initialise() >= 21
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers")
    assert {"budgets", "budget_lines", "budget_allocations", "job_cost_estimates"} <= tables
    assert customer is not None and customer["name"] == "Acme"


def test_budget_schema_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO budgets (reference, name, start_month, months, created_by, created_at)"
            " VALUES ('BUD-1', 'FY27', '2026-04', 12, 'sam', 'now')"
        )
        budget_id = conn.execute("SELECT id FROM budgets").fetchone()[0]
        conn.execute(
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'labour', '2026-04', 1000, 'sam', 'now')",
            (budget_id,),
        )
    bad = [
        # duplicate category/month
        (
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'labour', '2026-04', 5, 'sam', 'now')",
            (budget_id,),
        ),
        # negative amount
        (
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'fuel', '2026-04', -1, 'sam', 'now')",
            (budget_id,),
        ),
        # unknown category
        (
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'marketing', '2026-04', 5, 'sam', 'now')",
            (budget_id,),
        ),
        # month 13
        (
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'fuel', '2026-13', 5, 'sam', 'now')",
            (budget_id,),
        ),
        # estimate with neither hire nor job
        ("INSERT INTO job_cost_estimates (created_by, created_at) VALUES ('sam', 'now')", ()),
    ]
    for sql, params in bad:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql, params)
