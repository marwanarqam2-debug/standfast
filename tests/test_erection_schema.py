"""Migration 37 shape: erection plans and steps."""

from __future__ import annotations

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_migration_37_tables_exist(db: Database) -> None:
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as conn:
        names = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"erection_plans", "erection_steps"} <= names
