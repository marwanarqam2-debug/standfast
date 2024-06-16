"""Fleet cost, licence, defect and inspection-age reports."""

from __future__ import annotations

from datetime import date, timedelta

from standfast.fleet import record_inspection, record_licence
from standfast.fleet_reports import (
    defect_report,
    inspection_age_report,
    licence_report,
    vehicle_cost_report,
)
from standfast.fuel import log_fuel
from standfast.maintenance import create_maintenance_schedule, record_service
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def _seed(db: Database) -> tuple[int, int]:
    crew = create_crew(
        db,
        actor="sam",
        name="Alpha",
        members=[("Dee Driver", "driver"), ("No Licence", "driver")],
    )
    driver_id = int(crew["members"][0]["id"])
    vehicle = create_vehicle(db, actor="sam", registration="SF24 AAA", kind="truck")
    return driver_id, int(vehicle["id"])


def test_vehicle_cost_combines_fuel_maintenance_depreciation(db: Database) -> None:
    _, vehicle_id = _seed(db)
    log_fuel(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        logged_on=date(2026, 12, 1),
        odometer_km=10000,
        litres_millilitres=50000,
        cost_cents=6000,
        full_tank=True,
    )
    log_fuel(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        logged_on=date(2026, 12, 20),
        odometer_km=10500,
        litres_millilitres=40000,
        cost_cents=4800,
        full_tank=True,
    )
    schedule = create_maintenance_schedule(
        db,
        actor="sam",
        service_kind="service",
        vehicle_id=vehicle_id,
        interval_days=90,
        last_done_on=date(2026, 9, 10),
    )
    record_service(
        db,
        actor="sam",
        schedule_id=int(schedule["id"]),
        serviced_on=date(2026, 12, 10),
        performed_by="mech",
        cost_cents=25000,
    )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO assets (reference, kind, name, vehicle_id, acquired_on,"
            " cost_cents, life_months, created_by, created_at)"
            " VALUES ('AST-1', 'vehicle', 'Truck', ?, '2026-01-01', 1200000, 60,"
            " 'sam', ?)",
            (vehicle_id, db.now_iso()),
        )
        conn.execute(
            "INSERT INTO depreciation_entries (asset_id, period_month, amount_cents,"
            " book_value_cents, created_by, created_at)"
            " VALUES (1, '2026-12', 20000, 1000000, 'sam', ?)",
            (db.now_iso(),),
        )
    rows = vehicle_cost_report(db, period_start=date(2026, 12, 1), period_end=date(2026, 12, 31))
    assert len(rows) == 1
    row = rows[0]
    assert row["fuel_cents"] == 10800
    assert row["maintenance_cents"] == 25000
    assert row["depreciation_cents"] == 20000
    assert row["total_cents"] == 55800
    assert row["distance_km"] == 500
    assert row["cost_per_km_millicents"] == 111600


def test_vehicle_cost_no_distance_is_none(db: Database) -> None:
    _seed(db)
    rows = vehicle_cost_report(db, period_start=date(2026, 12, 1), period_end=date(2026, 12, 31))
    assert rows[0]["total_cents"] == 0
    assert rows[0]["distance_km"] is None
    assert rows[0]["cost_per_km_millicents"] is None


def test_licence_report_states(db: Database) -> None:
    driver_id, _ = _seed(db)
    record_licence(
        db,
        actor="sam",
        member_id=driver_id,
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=DAY + timedelta(days=30),
    )
    rows = {row["member_name"]: row for row in licence_report(db, as_of=DAY)}
    assert rows["Dee Driver"]["state"] == "expiring_soon"
    assert rows["Dee Driver"]["can_drive_kinds"] == ["flatbed", "other", "pickup", "truck", "van"]
    assert rows["No Licence"]["state"] == "unrecorded"
    assert rows["No Licence"]["can_drive_kinds"] == []


def test_defect_and_inspection_age_reports(db: Database) -> None:
    _, vehicle_id = _seed(db)
    create_vehicle(db, actor="sam", registration="SF24 BBB", kind="van")
    record_inspection(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        inspector="pat",
        inspected_on=DAY - timedelta(days=5),
        defects=[("brakes", "critical", "pedal"), ("mirror", "minor", "scratch")],
    )
    defects = defect_report(db, as_of=DAY)
    assert [row["item"] for row in defects] == ["brakes", "mirror"]
    assert defects[0]["age_days"] == 5
    assert defects[0]["out_of_service"] is True
    ages = {row["registration"]: row for row in inspection_age_report(db, as_of=DAY)}
    assert ages["SF24 AAA"]["state"] == "overdue"
    assert ages["SF24 AAA"]["out_of_service"] is True
    assert ages["SF24 BBB"]["state"] == "never_inspected"
