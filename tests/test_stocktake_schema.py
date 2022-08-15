"""Migration 9: stocktakes and count lines."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_9_upgrades_v8_database_and_preserves_data(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:8]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO components (sku, name, category, stock_total, created_at)"
        " VALUES ('TUBE-48', 'Tube', 'tube', 100, '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO yards (name, created_at) VALUES ('North', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO yard_locations (yard_id, code, created_at)"
        " VALUES (1, 'A1', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO component_locations (component_id, location_id, quantity, updated_at)"
        " VALUES (1, 1, 100, '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == 10
    assert database.initialise() == 10
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        located = fetch_one(read_conn, "SELECT quantity FROM component_locations")
    assert {"stocktakes", "stocktake_lines"} <= tables
    assert located is not None and located["quantity"] == 100


def test_stocktake_schema_constraints(db) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO yards (name, created_at) VALUES ('North', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO yard_locations (yard_id, code, created_at)"
            " VALUES (1, 'A1', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-48', 'Tube', 'tube', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO stocktakes (reference, yard_id, location_id, created_by, created_at)"
            " VALUES ('ST-000001', 1, 1, 'sam', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO stocktake_lines (stocktake_id, location_id, component_id,"
            " expected_quantity, counted_quantity, counted_by, counted_at,"
            " created_at, updated_at) VALUES (1, 1, 1, 100, 97, 'jo',"
            " '2026-01-02T00:00:00+00:00', '2026-01-01T00:00:00+00:00',"
            " '2026-01-02T00:00:00+00:00')"
        )
        line = fetch_one(conn, "SELECT variance_quantity FROM stocktake_lines")
    assert line is not None and line["variance_quantity"] == -3
    # The approver can never be the submitter, in the schema itself.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE stocktakes SET status = 'approved', submitted_by = 'sam',"
            " submitted_at = '2026-01-02T00:00:00+00:00', approved_by = 'sam',"
            " approved_at = '2026-01-03T00:00:00+00:00'"
        )
    # A recount is never by the original counter.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE stocktake_lines SET recount_quantity = 97, recount_by = 'jo',"
            " recount_at = '2026-01-03T00:00:00+00:00'"
        )
