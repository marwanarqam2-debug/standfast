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
