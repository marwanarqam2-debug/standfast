"""Migration 10: settings and document sequences upgrade a v9 database."""

from __future__ import annotations

import sqlite3

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_10_upgrades_v9_and_preserves_data(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:9]:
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
    assert database.initialise() == 10
    assert database.initialise() == 10
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers")
        settings = fetch_all(read_conn, "SELECT * FROM settings")
    assert {"settings", "document_sequences"} <= tables
    assert customer is not None and customer["name"] == "Acme"
    assert settings == []  # overrides only; defaults live in code
