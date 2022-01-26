from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.diary import get_job, list_jobs, overdue_jobs
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import add_line, cancel_hire, create_hire, dispatch_hire, reserve_hire
from standfast.jobs import cancel_job, complete_job, reschedule_job, schedule_job, start_job
from standfast.store import Database
from standfast.workforce import (
    add_crew_member,
    create_crew,
    create_vehicle,
    list_crews,
    list_vehicles,
    set_crew_status,
    set_vehicle_status,
)

DAY = date(2026, 1, 5)


@pytest.fixture
def yard(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=customer["id"], name="Riverside Tower")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=500,
    )
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Jo Mercer", "supervisor"), ("Pat Doyle", "scaffolder")],
    )
    vehicle = create_vehicle(
        db, actor=actor, registration="sf24 abc", kind="flatbed", capacity_kg=3500
    )
    return {"customer": customer, "site": site, "crew": crew, "vehicle": vehicle}


def make_hire(db: Database, actor: str, yard: dict, *, dispatch: bool = False) -> dict:
    hire = create_hire(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        site_id=yard["site"]["id"],
        start_date=DAY,
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-48-3M", quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire["id"])
    if dispatch:
        dispatch_hire(db, actor=actor, hire_id=hire["id"])
    return hire


def test_crew_and_vehicle_creation_rules(db: Database, actor: str, yard: dict) -> None:
    assert yard["crew"]["member_count"] == 2
    assert yard["vehicle"]["registration"] == "SF24 ABC"
    with pytest.raises(ConflictError) as raised:
        create_crew(db, actor=actor, name="Alpha")
    assert raised.value.code == "crew_exists"
    with pytest.raises(ConflictError) as raised:
        create_vehicle(db, actor=actor, registration="SF24 ABC")
    assert raised.value.code == "vehicle_exists"
    with pytest.raises(ValidationError) as raised:
        create_crew(db, actor=actor, name="Beta", members=[("Jo Mercer", "wizard")])
    assert raised.value.code == "role_invalid"
    crew = add_crew_member(
        db, actor=actor, crew_id=yard["crew"]["id"], name="Sam Reed", role="driver"
    )
    assert crew["member_count"] == 3
    with pytest.raises(ConflictError) as raised:
        add_crew_member(db, actor=actor, crew_id=yard["crew"]["id"], name="Sam Reed")
    assert raised.value.code == "crew_member_duplicate"
    assert [c["name"] for c in list_crews(db)] == ["Alpha"]
    assert [v["registration"] for v in list_vehicles(db, status="active")] == ["SF24 ABC"]


def test_schedule_erect_job_derives_customer_and_site(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
        vehicle_id=yard["vehicle"]["id"],
    )
    assert job["reference"] == "JOB-000001"
    assert job["status"] == "scheduled"
    assert job["customer_id"] == yard["customer"]["id"]
    assert job["site_id"] == yard["site"]["id"]
    assert job["crew_name"] == "Alpha"
    assert job["hire_reference"] == hire["reference"]


def test_crew_and_vehicle_conflicts_are_exact(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    other_crew = create_crew(db, actor=actor, name="Bravo")
    schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
        vehicle_id=yard["vehicle"]["id"],
    )
    # Overlapping crew, different vehicle: crew conflict.
    with pytest.raises(ConflictError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="11:00",
            end_time="13:00",
            hire_id=hire["id"],
            crew_id=yard["crew"]["id"],
        )
    assert raised.value.code == "crew_conflict"
    assert raised.value.exit_code == 1
    # Overlapping vehicle, different crew: vehicle conflict.
    with pytest.raises(ConflictError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="11:30",
            end_time="12:30",
            hire_id=hire["id"],
            crew_id=other_crew["id"],
            vehicle_id=yard["vehicle"]["id"],
        )
    assert raised.value.code == "vehicle_conflict"
    # Back-to-back is not an overlap.
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=DAY,
        start_time="12:00",
        end_time="13:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
        vehicle_id=yard["vehicle"]["id"],
    )
    assert job["status"] == "scheduled"
    # A different date never conflicts.
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 1, 6),
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
        vehicle_id=yard["vehicle"]["id"],
    )


def test_cancelled_job_frees_its_slot(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
    )
    cancelled = cancel_job(db, actor=actor, job_id=job["id"], reason="site not ready")
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_reason"] == "site not ready"
    replacement = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
    )
    assert replacement["reference"] != job["reference"]


def test_hire_state_rules_per_kind(db: Database, actor: str, yard: dict) -> None:
    reserved = make_hire(db, actor, yard)
    # Dismantle/inspect need the scaffold up: reserved is not enough.
    for kind in ("dismantle", "inspect"):
        with pytest.raises(StateError) as raised:
            schedule_job(
                db,
                actor=actor,
                kind=kind,
                scheduled_date=DAY,
                start_time="08:00",
                end_time="09:00",
                hire_id=reserved["id"],
            )
        assert raised.value.code == "job_hire_state_invalid"
    dispatch_hire(db, actor=actor, hire_id=reserved["id"])
    for kind in ("erect", "dismantle", "inspect", "collect", "repair"):
        job = schedule_job(
            db,
            actor=actor,
            kind=kind,
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=reserved["id"],
        )
        assert job["kind"] == kind


def test_cancelled_hire_accepts_no_jobs(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    cancel_hire(db, actor=actor, hire_id=hire["id"])
    with pytest.raises(StateError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=hire["id"],
        )
    assert raised.value.code == "job_hire_state_invalid"


def test_job_context_and_reference_validation(db: Database, actor: str, yard: dict) -> None:
    with pytest.raises(ValidationError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="erect",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            customer_id=yard["customer"]["id"],
        )
    assert raised.value.code == "job_hire_required"
    with pytest.raises(ValidationError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
        )
    assert raised.value.code == "job_context_required"
    with pytest.raises(NotFoundError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            customer_id=999,
        )
    assert raised.value.code == "customer_not_found"
    with pytest.raises(ValidationError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="9am",
            end_time="10:00",
            customer_id=yard["customer"]["id"],
        )
    assert raised.value.code == "time_invalid"
    with pytest.raises(ValidationError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="10:00",
            end_time="10:00",
            customer_id=yard["customer"]["id"],
        )
    assert raised.value.code == "time_range_invalid"


def test_inactive_crew_and_maintenance_vehicle_refused(
    db: Database, actor: str, yard: dict
) -> None:
    spare_crew = create_crew(db, actor=actor, name="Spare")
    set_crew_status(db, actor=actor, crew_id=spare_crew["id"], status="inactive")
    spare_vehicle = create_vehicle(db, actor=actor, registration="SF24 XYZ")
    set_vehicle_status(db, actor=actor, vehicle_id=spare_vehicle["id"], status="maintenance")
    with pytest.raises(ConflictError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            customer_id=yard["customer"]["id"],
            crew_id=spare_crew["id"],
        )
    assert raised.value.code == "crew_inactive"
    with pytest.raises(ConflictError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            customer_id=yard["customer"]["id"],
            vehicle_id=spare_vehicle["id"],
        )
    assert raised.value.code == "vehicle_not_active"


def test_crew_and_vehicle_cannot_leave_service_with_live_jobs(
    db: Database, actor: str, yard: dict
) -> None:
    hire = make_hire(db, actor, yard)
    schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
        vehicle_id=yard["vehicle"]["id"],
    )
    with pytest.raises(ConflictError) as raised:
        set_crew_status(db, actor=actor, crew_id=yard["crew"]["id"], status="inactive")
    assert raised.value.code == "crew_has_live_jobs"
    with pytest.raises(ConflictError) as raised:
        set_vehicle_status(db, actor=actor, vehicle_id=yard["vehicle"]["id"], status="retired")
    assert raised.value.code == "vehicle_has_live_jobs"


def test_job_state_machine(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
    )
    with pytest.raises(StateError) as raised:
        complete_job(db, actor=actor, job_id=job["id"])
    assert raised.value.code == "job_transition_invalid"
    started = start_job(db, actor=actor, job_id=job["id"])
    assert started["status"] == "in_progress"
    assert started["started_at"] is not None
    with pytest.raises(StateError):
        start_job(db, actor=actor, job_id=job["id"])
    completed = complete_job(db, actor=actor, job_id=job["id"])
    assert completed["status"] == "completed"
    assert completed["completed_at"] is not None
    with pytest.raises(StateError):
        cancel_job(db, actor=actor, job_id=job["id"])


def test_reschedule_rechecks_conflicts_and_state(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    first = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
    )
    second = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=DAY,
        start_time="13:00",
        end_time="14:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
    )
    with pytest.raises(ConflictError) as raised:
        reschedule_job(
            db,
            actor=actor,
            job_id=second["id"],
            scheduled_date=DAY,
            start_time="11:00",
            end_time="13:00",
        )
    assert raised.value.code == "crew_conflict"
    moved = reschedule_job(
        db,
        actor=actor,
        job_id=second["id"],
        scheduled_date=date(2026, 1, 6),
        start_time="08:00",
        end_time="09:00",
    )
    assert moved["scheduled_date"] == "2026-01-06"
    start_job(db, actor=actor, job_id=first["id"])
    with pytest.raises(StateError) as raised:
        reschedule_job(
            db,
            actor=actor,
            job_id=first["id"],
            scheduled_date=DAY,
            start_time="09:00",
            end_time="10:00",
        )
    assert raised.value.code == "job_transition_invalid"


def test_list_and_overdue_jobs(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard, dispatch=True)
    schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 1, 7),
        start_time="09:00",
        end_time="10:00",
        hire_id=hire["id"],
        crew_id=yard["crew"]["id"],
    )
    done = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 1, 6),
        start_time="08:00",
        end_time="09:00",
        hire_id=hire["id"],
    )
    start_job(db, actor=actor, job_id=done["id"])
    complete_job(db, actor=actor, job_id=done["id"])
    schedule_job(
        db,
        actor=actor,
        kind="collect",
        scheduled_date=date(2026, 1, 20),
        start_time="08:00",
        end_time="09:00",
        hire_id=hire["id"],
    )

    window = list_jobs(db, date_from=date(2026, 1, 6), date_to=date(2026, 1, 7))
    assert [j["kind"] for j in window] == ["deliver", "inspect"]
    assert [j["kind"] for j in list_jobs(db, crew_id=yard["crew"]["id"])] == ["inspect"]
    assert [j["kind"] for j in list_jobs(db, status="completed")] == ["deliver"]
    overdue = overdue_jobs(db, as_of=date(2026, 1, 10))
    assert [(j["kind"], j["days_overdue"]) for j in overdue] == [("inspect", 3)]
    assert get_job(db, done["id"])["status"] == "completed"
    with pytest.raises(NotFoundError) as raised:
        get_job(db, 999)
    assert raised.value.code == "job_not_found"


def test_list_jobs_filter_validation(db: Database) -> None:
    with pytest.raises(ValidationError) as raised:
        list_jobs(db, status="pending")
    assert raised.value.code == "job_status_invalid"
    with pytest.raises(ValidationError) as raised:
        list_jobs(db, kind="paint")
    assert raised.value.code == "job_kind_invalid"
    with pytest.raises(ValidationError) as raised:
        list_jobs(db, date_from=date(2026, 1, 10), date_to=date(2026, 1, 5))
    assert raised.value.code == "date_range_invalid"


def test_schedule_unknown_references(db: Database, actor: str, yard: dict) -> None:
    hire = make_hire(db, actor, yard)
    with pytest.raises(NotFoundError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="erect",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=999,
        )
    assert raised.value.code == "hire_not_found"
    with pytest.raises(NotFoundError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="erect",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=hire["id"],
            crew_id=999,
        )
    assert raised.value.code == "crew_not_found"
    with pytest.raises(NotFoundError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="erect",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=hire["id"],
            vehicle_id=999,
        )
    assert raised.value.code == "vehicle_not_found"
    with pytest.raises(ValidationError) as raised:
        schedule_job(
            db,
            actor=actor,
            kind="erect",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="09:00",
            hire_id=hire["id"],
            customer_id=999,
        )
    assert raised.value.code == "job_customer_mismatch"
