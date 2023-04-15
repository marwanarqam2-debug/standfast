"""Migration 19: cross-hire table and rebuilt availability view."""

from __future__ import annotations

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_cross_hire_schema_and_view(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "cross_hire_orders" in tables
        columns = {row[1] for row in conn.execute("PRAGMA table_info(component_availability)")}
        assert {"committed", "cross_hired", "owned_available", "available"} <= columns
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == MIGRATIONS[-1][0] >= 19
