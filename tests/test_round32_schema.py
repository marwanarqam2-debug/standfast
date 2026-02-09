"""Migration 60: component lifecycle events and expected life."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database

NOW = "2026-12-27T00:00:00+00:00"


def test_upgrade_v59_to_current_keeps_components(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 59:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, NOW),
        )
    conn.execute(
        "INSERT INTO components (sku, name, category, stock_total, created_at)"
        " VALUES ('TUBE-48', 'Tube 48mm', 'tube', 100, ?)",
        (NOW,),
    )
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as read:
        row = read.execute(
            "SELECT sku, stock_total, expected_life_years FROM components"
        ).fetchone()
        assert tuple(row) == ("TUBE-48", 100, 0)
        tables = {
            item[0] for item in read.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert "component_lifecycle_events" in tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_lifecycle_event_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-48', 'Tube 48mm', 'tube', ?)",
            (NOW,),
        )
        # unknown kinds are incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO component_lifecycle_events (component_id, kind,"
                " quantity, occurred_on, created_by, created_at)"
                " VALUES (1, 'lost', 5, '2026-01-01', 'sam', ?)",
                (NOW,),
            )
        # quantities are positive
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO component_lifecycle_events (component_id, kind,"
                " quantity, occurred_on, created_by, created_at)"
                " VALUES (1, 'acquired', 0, '2026-01-01', 'sam', ?)",
                (NOW,),
            )
        # unit costs are never negative
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO component_lifecycle_events (component_id, kind,"
                " quantity, occurred_on, unit_cost_cents, created_by, created_at)"
                " VALUES (1, 'acquired', 5, '2026-01-01', -1, 'sam', ?)",
                (NOW,),
            )
        # expected life is bounded; zero means unrecorded
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE components SET expected_life_years = 101 WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE components SET expected_life_years = -1 WHERE id = 1")
