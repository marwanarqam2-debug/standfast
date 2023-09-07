"""Migration 28 shape."""

from __future__ import annotations

from standfast.store import Database


def test_gate_movements_table(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert "gate_movements" in tables
