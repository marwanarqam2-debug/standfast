from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_migration_11_tables_and_defaults(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {
            "price_lists",
            "price_list_items",
            "duration_discounts",
            "price_change_history",
        } <= tables
        version = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        assert version["v"] >= 11


def test_migration_11_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01')")
        row = conn.execute("SELECT discount_basis_points, pricing_tier FROM customers").fetchone()
        assert row["discount_basis_points"] == 0
        assert row["pricing_tier"] is None
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO duration_discounts (min_weeks, discount_basis_points,"
            " created_by, created_at) VALUES (4, 10001, 'sam', '2026-01-01')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO price_lists (name, valid_from, valid_to, created_by, created_at)"
            " VALUES ('Bad', '2026-02-01', '2026-01-01', 'sam', '2026-01-01')"
        )
