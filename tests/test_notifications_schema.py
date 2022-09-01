from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_migration_12_tables_and_defaults(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01')")
        row = conn.execute(
            "SELECT contact_channel, notifications_opt_out FROM customers"
        ).fetchone()
        assert row["contact_channel"] == "email"
        assert row["notifications_opt_out"] == 0
        version = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        assert version["v"] >= 12


def test_migration_12_dedupe_and_status_constraints(db: Database) -> None:
    insert = (
        "INSERT INTO notifications (template_code, channel, dedupe_key, created_by,"
        " created_at) VALUES ('invoice_issued', 'email', 'k1', 'sam', '2026-01-01')"
    )
    with db.transaction() as conn:
        conn.execute(insert)
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(insert)
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO notifications (template_code, channel, status, created_by,"
            " created_at) VALUES ('x', 'email', 'cancelled', 'sam', '2026-01-01')"
        )
