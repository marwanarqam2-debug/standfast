"""Migration 38 shape: test regimes, batch tests, quarantine pool."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_migration_38_tables_and_pool(db: Database) -> None:
    assert db.initialise() == MIGRATIONS[-1][0] >= 38
    with db.read() as conn:
        names = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        columns = {row[1] for row in conn.execute("PRAGMA table_info(components)")}
        view = {row[1] for row in conn.execute("PRAGMA table_info(component_availability)")}
    assert {"test_regimes", "component_tests"} <= names
    assert "stock_quarantined" in columns
    assert {"stock_quarantined", "available", "owned_available"} <= view


def test_regime_target_exactly_one(db: Database) -> None:
    db.initialise()
    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO test_regimes (code, name, kind, method, interval_days,"
            " created_by, created_at) VALUES ('X', 'x', 'visual', 'look', 30,"
            " 'sam', '2026-12-25T00:00:00+00:00')"
        )


def test_batch_counts_must_reconcile(db: Database) -> None:
    db.initialise()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', '2026-12-25T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO component_tests (reference, component_id, kind,"
                " method, tested_on, quantity_tested, quantity_passed,"
                " quantity_failed, tester, created_by, created_at) VALUES"
                " ('TEST-1', 1, 'visual', 'look', '2026-12-25', 10, 9, 2,"
                " 'sam', 'sam', '2026-12-25T00:00:00+00:00')"
            )
