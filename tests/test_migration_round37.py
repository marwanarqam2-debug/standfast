"""Upgrade a v68 database to v70 keeping data."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v68_to_v70(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 68:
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
    assert db.initialise() == 71
    with db.read() as read_conn:
        customer = read_conn.execute("SELECT name FROM customers").fetchone()
        assert customer[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    for table in (
        "insurance_renewal_cases",
        "insurance_renewal_quotes",
        "customer_health_snapshots",
    ):
        assert table in tables
    assert db.initialise() == 71
