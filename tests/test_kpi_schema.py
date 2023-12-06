"""Migration 30 shape: one snapshot per day, threshold checks."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_kpi_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"kpi_snapshots", "kpi_snapshot_values", "kpi_thresholds"} <= tables


def test_one_snapshot_per_day_and_one_value_per_key(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kpi_snapshots (as_of, created_by, created_at)"
            " VALUES ('2026-01-01', 'sam', '2026-01-01T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO kpi_snapshots (as_of, created_by, created_at)"
                " VALUES ('2026-01-01', 'sam', '2026-01-01T00:00:00+00:00')"
            )
        conn.execute(
            "INSERT INTO kpi_snapshot_values (snapshot_id, kpi_key, value, unit)"
            " VALUES (1, 'units_out', 5, 'units')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO kpi_snapshot_values (snapshot_id, kpi_key, value, unit)"
                " VALUES (1, 'units_out', 6, 'units')"
            )


def test_threshold_needs_a_bound_and_bounds_must_agree(db: Database) -> None:
    with db.transaction() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO kpi_thresholds (kpi_key, updated_by, updated_at)"
                " VALUES ('units_out', 'sam', '2026-01-01T00:00:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO kpi_thresholds (kpi_key, min_value, max_value,"
                " updated_by, updated_at) VALUES ('units_out', 10, 5, 'sam',"
                " '2026-01-01T00:00:00+00:00')"
            )
