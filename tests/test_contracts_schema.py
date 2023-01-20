"""Migration 14: framework contracts upgrade a v13 database."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_14_upgrades_v13_and_preserves_data(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:13]:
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
    assert database.initialise() >= 14
    assert database.initialise() >= 14
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers")
        hire_columns = {row["name"] for row in fetch_all(read_conn, "PRAGMA table_info(hires)")}
    assert {
        "contracts",
        "contract_rebate_tiers",
        "call_off_orders",
        "call_off_lines",
        "contract_rebate_accruals",
    } <= tables
    assert customer is not None and customer["name"] == "Acme"
    assert "contract_id" in hire_columns


def test_migration_14_coherence_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01')")
    # Active without activation stamp, terminated without reason, and
    # an accrual period accrued twice are all refused by the schema.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on, ends_on,"
            " status, created_by, created_at)"
            " VALUES ('FC-1', 1, 'Framework', '2026-01-01', '2026-12-31',"
            " 'active', 'sam', '2026-01-01')"
        )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on, ends_on,"
            " created_by, created_at)"
            " VALUES ('FC-1', 1, 'Framework', '2026-01-01', '2026-12-31', 'sam', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO contract_rebate_accruals (contract_id, period_start, period_end,"
            " spend_cents, created_by, created_at)"
            " VALUES (1, '2026-01-01', '2026-03-31', 1000, 'sam', '2026-04-01')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO contract_rebate_accruals (contract_id, period_start, period_end,"
            " spend_cents, created_by, created_at)"
            " VALUES (1, '2026-01-01', '2026-03-31', 2000, 'sam', '2026-04-02')"
        )
