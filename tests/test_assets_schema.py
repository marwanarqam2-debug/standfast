"""Migration 15: fixed assets upgrade a v14 database."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_15_upgrades_v14_and_preserves_data(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:14]:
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
    assert database.initialise() >= 15
    assert database.initialise() >= 15
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers")
    assert {"assets", "depreciation_entries"} <= tables
    assert customer is not None and customer["name"] == "Acme"


def test_migration_15_coherence_checks(db: Database) -> None:
    insert = (
        "INSERT INTO assets (reference, kind, name, acquired_on, cost_cents,"
        " residual_cents, life_months, method, reducing_balance_bp, created_by, created_at)"
        " VALUES (?, 'equipment', 'Forklift', '2026-01-01', ?, ?, 60, ?, ?, 'sam', '2026-01-01')"
    )
    # Residual above cost refused.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(insert, ("FA-1", 1000, 2000, "straight_line", None))
    # Reducing balance without a rate refused; straight line with one too.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(insert, ("FA-1", 1000, 0, "reducing_balance", None))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(insert, ("FA-1", 1000, 0, "straight_line", 2000))
    with db.transaction() as conn:
        conn.execute(insert, ("FA-1", 1000, 0, "straight_line", None))
        conn.execute(
            "INSERT INTO depreciation_entries (asset_id, period_month, amount_cents,"
            " book_value_cents, created_by, created_at)"
            " VALUES (1, '2026-01', 17, 983, 'sam', '2026-02-01')"
        )
    # One entry per asset per month: a repeated run cannot double-post.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO depreciation_entries (asset_id, period_month, amount_cents,"
            " book_value_cents, created_by, created_at)"
            " VALUES (1, '2026-01', 17, 966, 'sam', '2026-02-02')"
        )
