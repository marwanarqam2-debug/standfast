"""Upgrade a v66 database to v68 keeping data."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v66_to_v68(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 66:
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
    assert db.initialise() == 70
    with db.read() as read_conn:
        customer = read_conn.execute("SELECT name FROM customers").fetchone()
        assert customer[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    for table in (
        "pricing_experiments",
        "pricing_experiment_assignments",
        "pricing_experiment_outcomes",
        "dismantle_plans",
        "dismantle_steps",
        "dismantle_recovery_lines",
    ):
        assert table in tables
    assert db.initialise() == 70
