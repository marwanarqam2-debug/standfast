"""Round 23 edge cases: upgrade path and gate interactions."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from standfast.catalogue import create_component, create_customer, get_component
from standfast.errors import ConflictError
from standfast.fleet import (
    check_driver_licence,
    record_inspection,
    record_licence,
    rectify_defect,
)
from standfast.jobs import schedule_job
from standfast.migrations import MIGRATIONS
from standfast.requests import convert_request, create_request, get_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def test_upgrade_v37_to_v40_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 37:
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
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert read_conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
    assert {
        "test_regimes",
        "component_tests",
        "vehicle_inspections",
        "vehicle_defects",
        "driver_licences",
        "service_requests",
    } <= tables


def test_quarantine_retest_releases_exactly(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=50,
    )
    regime = create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=50,
        quantity_failed=5,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
    )
    component = get_component(db, "TUBE-48-3M")
    assert component["stock_quarantined"] == 5
    assert component["available"] == 45
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=5,
        quantity_failed=1,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
        source_pool="quarantine",
    )
    component = get_component(db, "TUBE-48-3M")
    assert component["stock_quarantined"] == 1
    assert component["available"] == 49


def test_out_of_service_blocks_then_rectification_frees(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    inspection = record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal")],
    )
    with pytest.raises(ConflictError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="repair",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="10:00",
            customer_id=customer["id"],
            vehicle_id=vehicle["id"],
        )
    assert raised.value.code == "vehicle_out_of_service"
    rectify_defect(
        db,
        actor=actor,
        defect_id=inspection["defects"][0]["id"],
        rectified_by="mech",
        rectified_on=DAY,
    )
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="10:00",
        customer_id=customer["id"],
        vehicle_id=vehicle["id"],
    )
    assert job["status"] == "scheduled"


def test_licence_gate_grandfathered_until_first_record(db: Database, actor: str) -> None:
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Dee Driver", "driver"), ("Sam Second", "driver")],
    )
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    driver_id = crew["members"][0]["id"]
    with db.read() as conn:
        # No licence records for this driver: grandfathered, no refusal.
        check_driver_licence(conn, driver_id, vehicle_id=vehicle["id"], on_date=DAY)
    # A licence record for someone else does not end this driver's
    # grandfathering; recording his own (wrong-category) licence does.
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][1]["id"],
        category="C",
        licence_number="LIC-9",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    with db.read() as conn:
        check_driver_licence(conn, driver_id, vehicle_id=vehicle["id"], on_date=DAY)
    record_licence(
        db,
        actor=actor,
        member_id=driver_id,
        category="B",
        licence_number="LIC-1",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    with db.read() as conn, pytest.raises(ConflictError) as raised:
        check_driver_licence(conn, driver_id, vehicle_id=vehicle["id"], on_date=DAY)
    assert raised.value.code == "driver_licence_invalid"


def test_request_convert_is_atomic_on_job_refusal(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    request = create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="inspection",
        title="Inspect without a hire",
        requested_on=DAY,
    )
    # Inspection jobs require a hire; conversion must fail whole.
    with pytest.raises(Exception) as raised:
        convert_request(
            db, actor=actor, request_id=request["id"], scheduled_date=date(2026, 12, 28)
        )
    assert getattr(raised.value, "code", "") == "job_hire_required"
    after = get_request(db, request["id"], as_of=DAY)
    assert after["status"] == "new"
    assert after["scheduled_job_id"] is None
