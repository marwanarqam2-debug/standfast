"""Migration 24: tagged units upgrade a v23 database, constraints hold."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all


def test_migration_24_upgrades_v23(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:23]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.commit()
    conn.close()
    database = Database(path)
    assert database.initialise() >= 24
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"tagged_units", "scan_events"} <= tables


def test_tagged_schema_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('HOIST-1', 'Hoist', 'access', 'now')"
        )
        conn.execute(
            "INSERT INTO tagged_units (code, serial, component_id, created_by, created_at)"
            " VALUES ('TAG-001', 'SN-1', 1, 'sam', 'now')"
        )
    bad = [
        # duplicate code
        "INSERT INTO tagged_units (code, component_id, created_by, created_at)"
        " VALUES ('TAG-001', 1, 'sam', 'now')",
        # duplicate serial
        "INSERT INTO tagged_units (code, serial, component_id, created_by, created_at)"
        " VALUES ('TAG-002', 'SN-1', 1, 'sam', 'now')",
        # on_hire without a hire
        "INSERT INTO tagged_units (code, component_id, status, created_by, created_at)"
        " VALUES ('TAG-003', 1, 'on_hire', 'sam', 'now')",
        # unknown scan event
        "INSERT INTO scan_events (tagged_unit_id, event, created_by, created_at)"
        " VALUES (1, 'teleport', 'sam', 'now')",
        # out scan without hire
        "INSERT INTO scan_events (tagged_unit_id, event, created_by, created_at)"
        " VALUES (1, 'out', 'sam', 'now')",
    ]
    for sql in bad:
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(sql)
