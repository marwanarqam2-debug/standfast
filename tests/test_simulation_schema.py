"""Migration 41: simulation tables and upgrade path."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v40_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 40:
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
        assert read_conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"simulation_scenarios", "simulation_purchases", "simulation_runs"} <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_simulation_checks(db: Database) -> None:
    with db.transaction() as conn:
        base = (
            "INSERT INTO simulation_scenarios (reference, name, price_change_bp,"
            " horizon_weeks, created_by, created_at)"
            " VALUES (?, ?, ?, ?, 'sam', '2026-12-26T00:00:00+00:00')"
        )
        conn.execute(base, ("SCN-000001", "Baseline", 0, 13))
        # duplicate name refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("SCN-000002", "Baseline", 0, 13))
        # price cut beyond -90% refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("SCN-000003", "Fire sale", -9001, 13))
        # horizon beyond two years refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("SCN-000004", "Forever", 0, 105))
