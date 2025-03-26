"""Migrations 48-50: weather, subcontractor depth, disposal lots."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v47_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 47:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as read_conn:
        assert read_conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert "weather_records" in tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_weather_record_checks(db: Database) -> None:
    base = (
        "INSERT INTO weather_records (reference, kind, site_id, valid_date,"
        " condition, wind_kmh, gust_kmh, rain_mm, recorded_by, created_at)"
        " VALUES (?, ?, NULL, '2026-12-27', ?, ?, ?, ?, 'sam',"
        " '2026-12-26T00:00:00+00:00')"
    )
    with db.transaction() as conn:
        conn.execute(base, ("WX-000001", "forecast", "rain", 30, 45, 4))
        # gust below sustained wind is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("WX-000002", "forecast", "rain", 60, 45, 4))
        # one active general forecast per date
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("WX-000003", "forecast", "clear", 5, 8, 0))
        # condition is a closed list
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("WX-000004", "observation", "hail", 5, 8, 0))
