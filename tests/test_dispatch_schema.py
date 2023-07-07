"""Migration 20: dispatch and site-operations schema."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_schema_version_20(db: Database) -> None:
    assert MIGRATIONS[-1][0] >= 20
    with db.read() as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        site_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sites)").fetchall()}
    assert {
        "route_plans",
        "route_stops",
        "fuel_logs",
        "site_inductions",
        "site_access_items",
        "toolbox_talks",
        "toolbox_attendees",
        "site_diary_entries",
        "weather_delays",
        "snags",
    } <= tables
    assert {"grid_x_metres", "grid_y_metres"} <= site_columns


def test_snag_segregation_in_schema(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.catalogue import create_customer
    from standfast.hires import create_hire

    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 3, 2),
        expected_end_date=date(2026, 3, 30),
    )
    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO snags (reference, hire_id, title, status, raised_by,"
            " raised_on, rectified_by, rectified_on, verified_by, verified_on,"
            " created_at) VALUES ('SNG-X', ?, 'x', 'verified', 'sam',"
            " '2026-03-02', 'jo', '2026-03-03', 'jo', '2026-03-04', 'now')",
            (hire["id"],),
        )
