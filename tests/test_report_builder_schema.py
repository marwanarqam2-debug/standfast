"""Migration 31 shape: report definitions and version history."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def _definition(conn: sqlite3.Connection, name: str = "monday") -> int:
    cursor = conn.execute(
        "INSERT INTO report_definitions (name, entity, columns_json, created_by,"
        " created_at, updated_by, updated_at) VALUES (?, 'hires', '[\"id\"]', 'sam',"
        " '2026-01-01T00:00:00+00:00', 'sam', '2026-01-01T00:00:00+00:00')",
        (name,),
    )
    return int(cursor.lastrowid or 0)


def test_report_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"report_definitions", "report_definition_history"} <= tables


def test_name_unique_and_limit_bounded(db: Database) -> None:
    with db.transaction() as conn:
        _definition(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _definition(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO report_definitions (name, entity, columns_json, row_limit,"
                " created_by, created_at, updated_by, updated_at) VALUES ('x', 'hires',"
                " '[]', 10001, 'sam', '2026-01-01T00:00:00+00:00', 'sam',"
                " '2026-01-01T00:00:00+00:00')"
            )


def test_history_version_unique_per_definition(db: Database) -> None:
    with db.transaction() as conn:
        definition_id = _definition(conn)
        conn.execute(
            "INSERT INTO report_definition_history (definition_id, version, spec_json,"
            " changed_by, changed_at) VALUES (?, 1, '{}', 'sam',"
            " '2026-01-01T00:00:00+00:00')",
            (definition_id,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO report_definition_history (definition_id, version, spec_json,"
                " changed_by, changed_at) VALUES (?, 1, '{}', 'sam',"
                " '2026-01-01T00:00:00+00:00')",
                (definition_id,),
            )
