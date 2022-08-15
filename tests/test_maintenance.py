"""Maintenance schedules, service records and due reporting."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.maintenance import (
    create_maintenance_schedule,
    get_maintenance_schedule,
    list_maintenance_schedules,
    set_maintenance_schedule_status,
)
from standfast.store import Database
from standfast.workforce import create_vehicle
from standfast.yards import create_yard


def _vehicle(db: Database, actor: str) -> int:
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    return int(vehicle["id"])


def test_vehicle_schedule_defaults_next_due(db: Database, actor: str) -> None:
    vehicle_id = _vehicle(db, actor)
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="MOT",
        vehicle_id=vehicle_id,
        safety_critical=True,
        interval_days=365,
        last_done_on=date(2026, 1, 10),
    )
    assert schedule["service_kind"] == "mot"
    assert schedule["safety_critical"] is True
    assert schedule["next_due_on"] == "2027-01-10"
    assert schedule["vehicle_registration"] == "SF24 ABC"
    explicit = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="oil service",
        vehicle_id=vehicle_id,
        interval_km=10000,
        next_due_km=85000,
    )
    assert explicit["next_due_km"] == 85000
    assert explicit["next_due_on"] is None
    rows = list_maintenance_schedules(db, vehicle_id=vehicle_id)
    assert len(rows) == 2
    assert len(list_maintenance_schedules(db, safety_critical=True)) == 1


def test_equipment_schedule(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North Yard")
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="thorough examination",
        equipment_name="Forklift FL-2",
        yard_id=int(yard["id"]),
        safety_critical=True,
        interval_days=182,
        last_done_on=date(2026, 1, 1),
    )
    assert schedule["asset_kind"] == "equipment"
    assert schedule["next_due_on"] == "2026-07-02"
    assert schedule["yard_name"] == "North Yard"
    with pytest.raises(ValidationError) as exc:
        create_maintenance_schedule(
            db,
            actor=actor,
            service_kind="service",
            equipment_name="Telehandler",
            interval_km=5000,
        )
    assert exc.value.code == "maintenance_km_needs_vehicle"


def test_schedule_validation(db: Database, actor: str) -> None:
    vehicle_id = _vehicle(db, actor)
    with pytest.raises(ValidationError):
        create_maintenance_schedule(db, actor=actor, service_kind="mot", interval_days=365)
    with pytest.raises(ValidationError):
        create_maintenance_schedule(
            db,
            actor=actor,
            service_kind="mot",
            vehicle_id=vehicle_id,
            equipment_name="Forklift",
            interval_days=365,
        )
    with pytest.raises(ValidationError) as exc:
        create_maintenance_schedule(db, actor=actor, service_kind="mot", vehicle_id=vehicle_id)
    assert exc.value.code == "maintenance_interval_required"
    with pytest.raises(ValidationError):
        create_maintenance_schedule(
            db, actor=actor, service_kind="mot", vehicle_id=vehicle_id, interval_days=0
        )
    with pytest.raises(NotFoundError):
        create_maintenance_schedule(
            db, actor=actor, service_kind="mot", vehicle_id=99, interval_days=365
        )
    create_maintenance_schedule(
        db, actor=actor, service_kind="mot", vehicle_id=vehicle_id, interval_days=365
    )
    with pytest.raises(ConflictError) as exc:
        create_maintenance_schedule(
            db, actor=actor, service_kind="MOT", vehicle_id=vehicle_id, interval_days=365
        )
    assert exc.value.code == "maintenance_schedule_exists"


def test_schedule_status_and_reactivation_guard(db: Database, actor: str) -> None:
    vehicle_id = _vehicle(db, actor)
    first = create_maintenance_schedule(
        db, actor=actor, service_kind="mot", vehicle_id=vehicle_id, interval_days=365
    )
    set_maintenance_schedule_status(
        db, actor=actor, schedule_id=int(first["id"]), status="inactive"
    )
    second = create_maintenance_schedule(
        db, actor=actor, service_kind="mot", vehicle_id=vehicle_id, interval_days=365
    )
    with pytest.raises(ConflictError):
        set_maintenance_schedule_status(
            db, actor=actor, schedule_id=int(first["id"]), status="active"
        )
    set_maintenance_schedule_status(
        db, actor=actor, schedule_id=int(second["id"]), status="inactive"
    )
    reactivated = set_maintenance_schedule_status(
        db, actor=actor, schedule_id=int(first["id"]), status="active"
    )
    assert reactivated["status"] == "active"
    assert get_maintenance_schedule(db, int(first["id"]))["service_records"] == []


def test_record_service_resets_next_due(db: Database, actor: str) -> None:
    from standfast.maintenance import list_service_records, record_service
    from standfast.workforce import list_vehicles

    vehicle_id = _vehicle(db, actor)
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="full service",
        vehicle_id=vehicle_id,
        interval_days=180,
        interval_km=10000,
        last_done_on=date(2025, 7, 1),
        last_done_km=70000,
    )
    assert schedule["next_due_on"] == "2025-12-28"
    assert schedule["next_due_km"] == 80000
    # Serviced late, at higher mileage: both clocks restart from actuals.
    updated = record_service(
        db,
        actor=actor,
        schedule_id=int(schedule["id"]),
        serviced_on=date(2026, 1, 15),
        performed_by="City Garage",
        odometer_km=81500,
        cost_cents=32000,
    )
    assert updated["last_done_on"] == "2026-01-15"
    assert updated["next_due_on"] == "2026-07-14"
    assert updated["next_due_km"] == 91500
    assert updated["service_record"]["cost_cents"] == 32000
    assert list_vehicles(db)[0]["odometer_km"] == 81500
    records = list_service_records(db, schedule_id=int(schedule["id"]))
    assert len(records) == 1
    assert records[0]["performed_by"] == "City Garage"


def test_record_service_guards(db: Database, actor: str) -> None:
    from standfast.maintenance import record_service

    vehicle_id = _vehicle(db, actor)
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="oil service",
        vehicle_id=vehicle_id,
        interval_km=10000,
        last_done_km=70000,
    )
    schedule_id = int(schedule["id"])
    with pytest.raises(ValidationError) as exc:
        record_service(
            db,
            actor=actor,
            schedule_id=schedule_id,
            serviced_on=date(2026, 1, 15),
            performed_by="Garage",
        )
    assert exc.value.code == "odometer_required"
    with pytest.raises(ValidationError) as exc:
        record_service(
            db,
            actor=actor,
            schedule_id=schedule_id,
            serviced_on=date(2026, 1, 15),
            performed_by="Garage",
            odometer_km=69999,
        )
    assert exc.value.code == "odometer_rollback"
    with pytest.raises(ValidationError) as exc:
        record_service(
            db,
            actor=actor,
            schedule_id=schedule_id,
            serviced_on=date(2999, 1, 1),
            performed_by="Garage",
            odometer_km=71000,
        )
    assert exc.value.code == "service_date_in_future"
    record_service(
        db,
        actor=actor,
        schedule_id=schedule_id,
        serviced_on=date(2026, 1, 15),
        performed_by="Garage",
        odometer_km=71000,
    )
    with pytest.raises(ValidationError):
        record_service(
            db,
            actor=actor,
            schedule_id=schedule_id,
            serviced_on=date(2026, 1, 14),
            performed_by="Garage",
            odometer_km=71500,
        )
    set_maintenance_schedule_status(db, actor=actor, schedule_id=schedule_id, status="inactive")
    with pytest.raises(ConflictError):
        record_service(
            db,
            actor=actor,
            schedule_id=schedule_id,
            serviced_on=date(2026, 2, 1),
            performed_by="Garage",
            odometer_km=72000,
        )


def test_maintenance_due_boundaries(db: Database, actor: str) -> None:
    from standfast.analytics.maintenance import maintenance_due
    from standfast.maintenance import record_service

    vehicle_id = _vehicle(db, actor)
    mot = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="mot",
        vehicle_id=vehicle_id,
        safety_critical=True,
        interval_days=365,
        next_due_on=date(2026, 2, 1),
    )
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="oil service",
        vehicle_id=vehicle_id,
        interval_km=10000,
        next_due_km=80000,
    )
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="thorough examination",
        equipment_name="Forklift FL-2",
        interval_days=182,
        next_due_on=date(2026, 6, 1),
    )
    # On the due date the MOT is due soon (0 days), not overdue.
    rows = maintenance_due(db, as_of=date(2026, 2, 1))
    assert [row["service_kind"] for row in rows] == ["mot"]
    assert rows[0]["status"] == "due_soon"
    assert rows[0]["days_until_due"] == 0
    # The day after, it is overdue by one day.
    rows = maintenance_due(db, as_of=date(2026, 2, 2))
    assert rows[0]["status"] == "overdue"
    assert rows[0]["days_overdue"] == 1
    # Within-window includes the forklift only when the window reaches it.
    rows = maintenance_due(db, as_of=date(2026, 2, 2), within_days=30)
    assert "thorough examination" not in [row["service_kind"] for row in rows]
    rows = maintenance_due(db, as_of=date(2026, 2, 2), within_days=200)
    assert "thorough examination" in [row["service_kind"] for row in rows]
    # Kilometre limit: due soon within 1000 km, overdue at the limit.
    record_service(
        db,
        actor=actor,
        schedule_id=int(mot["id"]),
        serviced_on=date(2026, 2, 2),
        performed_by="Garage",
        odometer_km=79500,
    )
    rows = maintenance_due(db, as_of=date(2026, 2, 3))
    oil = [row for row in rows if row["service_kind"] == "oil service"]
    assert oil and oil[0]["status"] == "due_soon"
    assert oil[0]["km_until_due"] == 500
    with db.transaction() as conn:
        conn.execute("UPDATE vehicles SET odometer_km = 80000 WHERE id = ?", (vehicle_id,))
    rows = maintenance_due(db, as_of=date(2026, 2, 3))
    oil = [row for row in rows if row["service_kind"] == "oil service"]
    assert oil[0]["status"] == "overdue"
    assert oil[0]["km_until_due"] == 0
    # include_all shows healthy schedules too; inactive never show.
    all_rows = maintenance_due(db, as_of=date(2026, 2, 3), include_all=True)
    assert {row["service_kind"] for row in all_rows} == {
        "mot",
        "oil service",
        "thorough examination",
    }


def test_safety_critical_overdue_blocks_job_planning(db: Database, actor: str) -> None:
    from standfast.catalogue import create_customer
    from standfast.jobs import reschedule_job, schedule_job

    vehicle_id = _vehicle(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="mot",
        vehicle_id=vehicle_id,
        safety_critical=True,
        interval_days=365,
        next_due_on=date(2026, 2, 1),
    )
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="valet",
        vehicle_id=vehicle_id,
        safety_critical=False,
        interval_days=30,
        next_due_on=date(2026, 1, 1),
    )
    # On the due date itself planning is allowed; the routine valet
    # being long overdue does not block anything.
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 2, 1),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        vehicle_id=vehicle_id,
    )
    # The day after the MOT falls due, planning is refused.
    with pytest.raises(ConflictError) as exc:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=date(2026, 2, 2),
            start_time="08:00",
            end_time="10:00",
            customer_id=int(customer["id"]),
            vehicle_id=vehicle_id,
        )
    assert exc.value.code == "vehicle_maintenance_overdue"
    assert "mot" in exc.value.message
    # Rescheduling into the overdue period is refused too.
    with pytest.raises(ConflictError):
        reschedule_job(
            db,
            actor=actor,
            job_id=int(job["id"]),
            scheduled_date=date(2026, 2, 3),
            start_time="08:00",
            end_time="10:00",
        )
    # Recording the MOT unblocks planning.
    from standfast.maintenance import list_maintenance_schedules, record_service

    mot = next(s for s in list_maintenance_schedules(db) if s["service_kind"] == "mot")
    record_service(
        db,
        actor=actor,
        schedule_id=int(mot["id"]),
        serviced_on=date(2026, 2, 1),
        performed_by="Garage",
    )
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        vehicle_id=vehicle_id,
    )


def test_safety_critical_km_limit_blocks_planning(db: Database, actor: str) -> None:
    from standfast.catalogue import create_customer
    from standfast.jobs import schedule_job

    vehicle_id = _vehicle(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="brake inspection",
        vehicle_id=vehicle_id,
        safety_critical=True,
        interval_km=20000,
        next_due_km=80000,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE vehicles SET odometer_km = 79999 WHERE id = ?", (vehicle_id,))
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 3, 1),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        vehicle_id=vehicle_id,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE vehicles SET odometer_km = 80000 WHERE id = ?", (vehicle_id,))
    with pytest.raises(ConflictError) as exc:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=date(2026, 3, 2),
            start_time="08:00",
            end_time="10:00",
            customer_id=int(customer["id"]),
            vehicle_id=vehicle_id,
        )
    assert exc.value.code == "vehicle_maintenance_overdue"
    assert "80000" in exc.value.message


def test_safety_critical_overdue_blocks_delivery_planning(db: Database, actor: str) -> None:
    from standfast.catalogue import create_component, create_customer
    from standfast.deliveries import plan_delivery
    from standfast.delivery_amendments import reschedule_delivery
    from standfast.hires import add_line, create_hire, reserve_hire

    vehicle_id = _vehicle(db, actor)
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=50)
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="mot",
        vehicle_id=vehicle_id,
        safety_critical=True,
        interval_days=365,
        next_due_on=date(2026, 1, 10),
    )
    delivery = plan_delivery(
        db,
        actor=actor,
        kind="delivery",
        hire_id=int(hire["id"]),
        vehicle_id=vehicle_id,
        scheduled_date=date(2026, 1, 10),
        window_start="08:00",
        window_end="10:00",
    )
    with pytest.raises(ConflictError) as exc:
        plan_delivery(
            db,
            actor=actor,
            kind="delivery",
            hire_id=int(hire["id"]),
            vehicle_id=vehicle_id,
            scheduled_date=date(2026, 1, 11),
            window_start="08:00",
            window_end="10:00",
        )
    assert exc.value.code == "vehicle_maintenance_overdue"
    with pytest.raises(ConflictError):
        reschedule_delivery(
            db,
            actor=actor,
            delivery_id=int(delivery["id"]),
            scheduled_date=date(2026, 1, 12),
            window_start="08:00",
            window_end="10:00",
        )


def test_maintenance_more_validation(db: Database, actor: str) -> None:
    from standfast.maintenance import check_vehicle_maintenance, record_service
    from standfast.workforce import set_vehicle_status

    vehicle_id = _vehicle(db, actor)
    with pytest.raises(NotFoundError):
        get_maintenance_schedule(db, 99)
    with pytest.raises(ValidationError) as exc:
        create_maintenance_schedule(
            db,
            actor=actor,
            service_kind="oil",
            vehicle_id=vehicle_id,
            interval_km=10000,
            next_due_on=date(2026, 6, 1),
        )
    assert exc.value.code == "maintenance_interval_mismatch"
    with pytest.raises(ValidationError):
        create_maintenance_schedule(
            db,
            actor=actor,
            service_kind="mot",
            vehicle_id=vehicle_id,
            interval_days=365,
            next_due_km=80000,
        )
    with pytest.raises(NotFoundError):
        create_maintenance_schedule(
            db,
            actor=actor,
            service_kind="check",
            equipment_name="Forklift",
            yard_id=99,
            interval_days=30,
        )
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="oil",
        vehicle_id=vehicle_id,
        interval_km=10000,
        next_due_km=80000,
    )
    assert len(list_maintenance_schedules(db, status="active")) == 1
    assert list_maintenance_schedules(db, status="inactive") == []
    # Odometer below the vehicle's recorded reading is refused even
    # when the schedule itself has no last-done reading.
    with db.transaction() as conn:
        conn.execute("UPDATE vehicles SET odometer_km = 75000 WHERE id = ?", (vehicle_id,))
    with pytest.raises(ValidationError) as exc:
        record_service(
            db,
            actor=actor,
            schedule_id=int(schedule["id"]),
            serviced_on=date(2026, 1, 15),
            performed_by="Garage",
            odometer_km=74000,
        )
    assert exc.value.code == "odometer_rollback"
    with db.read() as conn, pytest.raises(NotFoundError):
        check_vehicle_maintenance(conn, 99, date(2026, 1, 15))
    set_vehicle_status(db, actor=actor, vehicle_id=vehicle_id, status="retired")
    with pytest.raises(ConflictError) as exc:
        create_maintenance_schedule(
            db, actor=actor, service_kind="mot", vehicle_id=vehicle_id, interval_days=365
        )
    assert exc.value.code == "vehicle_retired"
