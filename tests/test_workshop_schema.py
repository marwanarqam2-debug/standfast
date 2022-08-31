"""Migration 7: suppliers, purchasing, repair orders, maintenance."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_7_upgrades_v6_database_and_preserves_data(tmp_path) -> None:
    """A v6 yard gains the workshop tables; stock and vehicles survive."""
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:6]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO components (sku, name, category, stock_total, stock_damaged, created_at)"
        " VALUES ('BOARD-225', 'Scaffold board', 'board', 100, 5, '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO vehicles (registration, kind, capacity_kg, payload_kg, created_at)"
        " VALUES ('SF24 ABC', 'flatbed', 3500, 3500, '2026-01-01T00:00:00+00:00')"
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
        component = fetch_one(read_conn, "SELECT * FROM components")
        vehicle = fetch_one(read_conn, "SELECT * FROM vehicles")
    assert {
        "suppliers",
        "supplier_components",
        "purchase_orders",
        "purchase_order_lines",
        "goods_receipts",
        "goods_receipt_lines",
        "repair_orders",
        "repair_parts",
        "maintenance_schedules",
        "service_records",
    } <= tables
    assert component is not None
    assert component["stock_total"] == 100
    assert component["stock_damaged"] == 5
    assert component["reorder_point"] == 0  # not configured until set
    assert vehicle is not None
    assert vehicle["payload_kg"] == 3500
    assert vehicle["odometer_km"] == 0


def _seed_parents(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, stock_damaged, created_at)"
            " VALUES ('BOARD-225', 'Scaffold board', 'board', 100, 5, ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO hires (reference, customer_id, start_date, expected_end_date,"
            " created_by, created_at) VALUES ('SF-000001', 1, '2026-01-05', '2026-02-02',"
            " 'sam', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO vehicles (registration, created_at) VALUES ('SF24 ABC', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO suppliers (name, created_at) VALUES ('TubeCo', ?)", (db.now_iso(),)
        )


def test_migration_7_constraints_reject_bad_rows(db: Database) -> None:
    _seed_parents(db)
    bad_statements = [
        # Supplier names and price-list rows are unique.
        "INSERT INTO suppliers (name, created_at) VALUES ('TubeCo', '2026-01-01')",
        "INSERT INTO supplier_components (supplier_id, component_id, unit_price_cents,"
        " created_at, updated_at) VALUES (1, 1, -1, '2026-01-01', '2026-01-01')",
        "INSERT INTO supplier_components (supplier_id, component_id, unit_price_cents,"
        " minimum_order_quantity, created_at, updated_at)"
        " VALUES (1, 1, 100, 0, '2026-01-01', '2026-01-01')",
        # A purchase order total reconciles with subtotal plus tax, and a
        # cancelled order needs its reason; a sent order needs its date.
        "INSERT INTO purchase_orders (reference, supplier_id, subtotal_cents, tax_cents,"
        " total_cents, created_by, created_at)"
        " VALUES ('PO-X1', 1, 100, 20, 119, 'sam', '2026-01-01')",
        "INSERT INTO purchase_orders (reference, supplier_id, status, created_by, created_at)"
        " VALUES ('PO-X2', 1, 'cancelled', 'sam', '2026-01-01')",
        "INSERT INTO purchase_orders (reference, supplier_id, status, created_by, created_at)"
        " VALUES ('PO-X3', 1, 'sent', 'sam', '2026-01-01')",
        "INSERT INTO purchase_orders (reference, supplier_id, status, sent_on, expected_on,"
        " created_by, created_at)"
        " VALUES ('PO-X4', 1, 'sent', '2026-01-10', '2026-01-09', 'sam', '2026-01-01')",
        # Repair source and its provenance id must agree.
        "INSERT INTO repair_orders (reference, component_id, quantity, source,"
        " fault_description, raised_on, created_by, created_at)"
        " VALUES ('RO-X1', 1, 1, 'hire', 'split end', '2026-01-05', 'sam', '2026-01-01')",
        "INSERT INTO repair_orders (reference, component_id, quantity, source, source_hire_id,"
        " fault_description, raised_on, created_by, created_at)"
        " VALUES ('RO-X2', 1, 1, 'stock', 1, 'split end', '2026-01-05', 'sam', '2026-01-01')",
        # Outcomes only on terminal orders, with reasons and dates.
        "INSERT INTO repair_orders (reference, component_id, quantity, status, outcome,"
        " fault_description, raised_on, created_by, created_at)"
        " VALUES ('RO-X3', 1, 1, 'queued', 'repaired', 'split', '2026-01-05', 'sam', '2026-01-01')",
        "INSERT INTO repair_orders (reference, component_id, quantity, status, outcome,"
        " fault_description, raised_on, completed_on, created_by, created_at)"
        " VALUES ('RO-X4', 1, 1, 'scrapped', 'scrapped', 'split', '2026-01-05',"
        " '2026-01-06', 'sam', '2026-01-01')",
        "INSERT INTO repair_orders (reference, component_id, quantity, status,"
        " fault_description, raised_on, created_by, created_at)"
        " VALUES ('RO-X5', 1, 1, 'cancelled', 'split', '2026-01-05', 'sam', '2026-01-01')",
        # Repair cost reconciles labour plus parts.
        "INSERT INTO repair_orders (reference, component_id, quantity, fault_description,"
        " labour_cost_cents, parts_cost_cents, total_cost_cents, raised_on, created_by,"
        " created_at) VALUES ('RO-X6', 1, 1, 'split', 100, 50, 149, '2026-01-05',"
        " 'sam', '2026-01-01')",
        # A schedule is for a vehicle xor a named equipment item, needs an
        # interval, and its next-due fields match the intervals given.
        "INSERT INTO maintenance_schedules (asset_kind, service_kind, interval_days,"
        " next_due_on, created_by, created_at)"
        " VALUES ('vehicle', 'mot', 365, '2027-01-01', 'sam', '2026-01-01')",
        "INSERT INTO maintenance_schedules (asset_kind, vehicle_id, equipment_name,"
        " service_kind, interval_days, next_due_on, created_by, created_at)"
        " VALUES ('vehicle', 1, 'Forklift', 'mot', 365, '2027-01-01', 'sam', '2026-01-01')",
        "INSERT INTO maintenance_schedules (asset_kind, vehicle_id, service_kind,"
        " created_by, created_at) VALUES ('vehicle', 1, 'mot', 'sam', '2026-01-01')",
        "INSERT INTO maintenance_schedules (asset_kind, vehicle_id, service_kind,"
        " interval_days, created_by, created_at)"
        " VALUES ('vehicle', 1, 'mot', 365, 'sam', '2026-01-01')",
        "INSERT INTO maintenance_schedules (asset_kind, equipment_name, service_kind,"
        " interval_km, next_due_km, created_by, created_at)"
        " VALUES ('equipment', 'Forklift', 'service', 5000, 5000, 'sam', '2026-01-01')",
    ]
    for statement in bad_statements:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO purchase_orders (reference, supplier_id, created_by, created_at)"
            " VALUES ('PO-000001', 1, 'sam', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO repair_orders (reference, component_id, quantity, fault_description,"
            " raised_on, created_by, created_at)"
            " VALUES ('RO-000001', 1, 2, 'split ends', '2026-01-05', 'sam', '2026-01-01')"
        )
    bad_lines = [
        # Received cannot exceed ordered; amounts reconcile.
        "INSERT INTO purchase_order_lines (purchase_order_id, component_id, quantity,"
        " received_quantity, unit_price_cents, amount_cents, created_at)"
        " VALUES (1, 1, 5, 6, 100, 500, '2026-01-01')",
        "INSERT INTO purchase_order_lines (purchase_order_id, component_id, quantity,"
        " unit_price_cents, amount_cents, created_at)"
        " VALUES (1, 1, 5, 100, 501, '2026-01-01')",
        "INSERT INTO repair_parts (repair_order_id, component_id, quantity, unit_cost_cents,"
        " amount_cents, created_at) VALUES (1, 1, 2, 100, 199, '2026-01-01')",
    ]
    for statement in bad_lines:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)
