"""Migration 39 shape: vehicle inspections, defects, licences."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_migration_39_tables_exist(db: Database) -> None:
    assert db.initialise() == MIGRATIONS[-1][0] >= 39
    with db.read() as conn:
        names = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"vehicle_inspections", "vehicle_defects", "driver_licences"} <= names


def test_defect_rectification_coherence(db: Database) -> None:
    db.initialise()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO vehicles (registration, created_at)"
            " VALUES ('AB12 CDE', '2026-12-25T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO vehicle_inspections (reference, vehicle_id, inspected_on,"
            " inspector, result, created_by, created_at) VALUES"
            " ('VINSP-1', 1, '2026-12-25', 'pat', 'fail', 'sam',"
            " '2026-12-25T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO vehicle_defects (inspection_id, vehicle_id, item,"
                " severity, description, status, created_by, created_at) VALUES"
                " (1, 1, 'brakes', 'critical', 'no pedal', 'rectified', 'sam',"
                " '2026-12-25T00:00:00+00:00')"
            )
