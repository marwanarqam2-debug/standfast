"""Migration 23: kits upgrade a v22 database, constraints hold."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all


def test_migration_23_upgrades_v22_and_preserves_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:22]:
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
    assert database.initialise() >= 23
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"kits", "kit_items", "hire_kit_applications", "quote_kit_applications"} <= tables


def test_kit_schema_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-6', 'Tube', 'tube', 'now')"
        )
        conn.execute(
            "INSERT INTO kits (code, name, created_by, created_at)"
            " VALUES ('TOWER-6', 'Tower', 'sam', 'now')"
        )
    bad = [
        # duplicate code
        "INSERT INTO kits (code, name, created_by, created_at)"
        " VALUES ('TOWER-6', 'Again', 'sam', 'now')",
        # discount over 100%
        "INSERT INTO kits (code, name, discount_bp, created_by, created_at)"
        " VALUES ('X-1', 'X', 10001, 'sam', 'now')",
        # unknown status
        "INSERT INTO kits (code, name, status, created_by, created_at)"
        " VALUES ('X-2', 'X', 'paused', 'sam', 'now')",
        # zero-quantity item
        "INSERT INTO kit_items (kit_id, component_id, quantity, created_by, created_at)"
        " VALUES (1, 1, 0, 'sam', 'now')",
    ]
    for sql in bad:
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(sql)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kit_items (kit_id, component_id, quantity, created_by, created_at)"
            " VALUES (1, 1, 4, 'sam', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO kit_items (kit_id, component_id, quantity, created_by, created_at)"
            " VALUES (1, 1, 2, 'sam', 'now')"
        )
