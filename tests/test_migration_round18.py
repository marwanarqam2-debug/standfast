"""Upgrade a v25 database to v28 keeping data; view gains hp_committed."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v25_to_v28(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 25:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO components (sku, name, category, stock_total, created_at)"
        " VALUES ('TUBE-48', 'Steel tube', 'tube', 100, '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as read_conn:
        customer = read_conn.execute("SELECT name FROM customers").fetchone()
        assert customer[0] == "Acme"
        row = read_conn.execute(
            "SELECT hp_committed, owned_available, available FROM component_availability"
        ).fetchone()
        assert tuple(row) == (0, 100, 100)
        tables = {
            r[0] for r in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"hp_agreements", "waste_consignments", "gate_movements"} <= tables
    # Idempotent: a second initialise changes nothing.
    assert db.initialise() == MIGRATIONS[-1][0]
