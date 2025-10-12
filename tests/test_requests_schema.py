"""Migration 40: service_requests table and upgrade path."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v39_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 39:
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
    assert "service_requests" in tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_service_request_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
        base = (
            "INSERT INTO service_requests (reference, customer_id, kind, title,"
            " requested_on, sla_due_on, sla_days, created_by, created_at)"
            " VALUES (?, 1, ?, 'Ask', '2026-12-25', '2026-12-30', 5, 'sam',"
            " '2026-12-25T00:00:00+00:00')"
        )
        conn.execute(base, ("REQ-000001", "repair"))
        # extend without an extend-to date is refused by the schema
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("REQ-000002", "extend"))
        # unknown kind is refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("REQ-000003", "bogus"))
