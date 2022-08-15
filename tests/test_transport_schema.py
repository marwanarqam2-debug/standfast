"""Migration 6: yards, locations, deliveries and vehicle payload."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_6_upgrades_v5_database_and_backfills_payload(tmp_path) -> None:
    """A v5 yard gains transport tables; vehicle capacity becomes payload."""
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:5]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO vehicles (registration, kind, capacity_kg, created_at)"
        " VALUES ('SF24 ABC', 'flatbed', 3500, '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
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
        vehicle = fetch_one(read_conn, "SELECT * FROM vehicles")
        customer = fetch_one(read_conn, "SELECT name FROM customers")
    assert {"yards", "yard_locations", "component_locations", "deliveries", "delivery_lines"} <= (
        tables
    )
    assert vehicle is not None
    assert vehicle["payload_kg"] == 3500  # backfilled from capacity_kg
    assert vehicle["volume_litres"] == 0
    assert vehicle["status"] == "active"
    assert customer == {"name": "Acme"}


def _seed_parents(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('BOARD-225', 'Scaffold board', 'board', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO hires (reference, customer_id, start_date, expected_end_date,"
            " created_by, created_at) VALUES ('SF-000001', 1, '2026-01-05', '2026-02-02',"
            " 'sam', ?)",
            (db.now_iso(),),
        )
        conn.execute("INSERT INTO yards (name, created_at) VALUES ('North', ?)", (db.now_iso(),))
        conn.execute("INSERT INTO yards (name, created_at) VALUES ('South', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO yard_locations (yard_id, code, created_at) VALUES (1, 'A1', ?)",
            (db.now_iso(),),
        )


def test_migration_6_constraints_reject_bad_rows(db: Database) -> None:
    _seed_parents(db)
    delivery = (
        "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
        " window_end, created_by, created_at) VALUES ({}, 'delivery', 1, '2026-01-05',"
        " '08:00', '10:00', 'sam', '2026-01-01')"
    )
    bad_statements = [
        # Location codes are unique within a yard.
        "INSERT INTO yard_locations (yard_id, code, created_at) VALUES (1, 'A1', '2026-01-01')",
        # Location kind and pool are closed vocabularies.
        "INSERT INTO yard_locations (yard_id, code, kind, created_at)"
        " VALUES (1, 'B2', 'shelf', '2026-01-01')",
        "INSERT INTO component_locations (component_id, location_id, condition_pool,"
        " quantity, updated_at) VALUES (1, 1, 'quarantine', 1, '2026-01-01')",
        "INSERT INTO component_locations (component_id, location_id, quantity, updated_at)"
        " VALUES (1, 1, -1, '2026-01-01')",
        # A delivery window cannot run backwards.
        delivery.format("'DLV-X1'").replace("'10:00'", "'08:00'"),
        # Charge must reconcile with its breakdown.
        "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
        " window_end, base_rate_cents, charge_cents, created_by, created_at)"
        " VALUES ('DLV-X2', 'delivery', 1, '2026-01-05', '08:00', '10:00', 100, 99,"
        " 'sam', '2026-01-01')",
        # Only transfers may omit the hire, and they need two different yards.
        "INSERT INTO deliveries (reference, kind, scheduled_date, window_start, window_end,"
        " created_by, created_at) VALUES ('DLV-X3', 'delivery', '2026-01-05', '08:00',"
        " '10:00', 'sam', '2026-01-01')",
        "INSERT INTO deliveries (reference, kind, from_yard_id, to_yard_id, scheduled_date,"
        " window_start, window_end, created_by, created_at) VALUES ('DLV-X4', 'transfer',"
        " 1, 1, '2026-01-05', '08:00', '10:00', 'sam', '2026-01-01')",
        # Proof of delivery is mandatory once delivered.
        "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
        " window_end, status, created_by, created_at) VALUES ('DLV-X5', 'delivery', 1,"
        " '2026-01-05', '08:00', '10:00', 'delivered', 'sam', '2026-01-01')",
        # Failure and cancellation need their reasons.
        "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
        " window_end, status, created_by, created_at) VALUES ('DLV-X6', 'delivery', 1,"
        " '2026-01-05', '08:00', '10:00', 'failed', 'sam', '2026-01-01')",
        "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
        " window_end, status, created_by, created_at) VALUES ('DLV-X7', 'delivery', 1,"
        " '2026-01-05', '08:00', '10:00', 'cancelled', 'sam', '2026-01-01')",
    ]
    for statement in bad_statements:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)

    with db.transaction() as conn:
        conn.execute(delivery.format("'DLV-000001'"))
    bad_lines = [
        # Loaded cannot exceed planned; delivered cannot exceed loaded.
        "INSERT INTO delivery_lines (delivery_id, component_id, quantity, loaded_quantity)"
        " VALUES (1, 1, 5, 6)",
        "INSERT INTO delivery_lines (delivery_id, component_id, quantity, loaded_quantity,"
        " delivered_quantity) VALUES (1, 1, 5, 3, 4)",
        "INSERT INTO delivery_lines (delivery_id, component_id, quantity) VALUES (1, 1, 0)",
    ]
    for statement in bad_lines:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)
