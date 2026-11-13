"""Upgrade a v70 database to v71 keeping data."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v70_to_v71(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 70:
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
    assert db.initialise() == 72
    with db.read() as read_conn:
        customer = read_conn.execute("SELECT name FROM customers").fetchone()
        assert customer[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        columns = {row[1] for row in read_conn.execute("PRAGMA table_info(goods_receipt_lines)")}
    for table in ("handover_certificates", "supplier_review_cases"):
        assert table in tables
    assert "rejected_quantity" in columns
    assert db.initialise() == 72
