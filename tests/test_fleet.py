"""Fleet inspections, defects, licences and gates."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError
from standfast.fleet import (
    check_driver_licence,
    check_vehicle_in_service,
    list_defects,
    list_inspections,
    list_licences,
    record_inspection,
    record_licence,
    rectify_defect,
    revoke_licence,
)
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def _seed(db: Database) -> tuple[int, int]:
    crew = create_crew(db, actor="sam", name="Alpha", members=[("Dee Driver", "driver")])
    driver_id = int(crew["members"][0]["id"])
    vehicle = create_vehicle(db, actor="sam", registration="SF24 AAA", kind="truck")
    return driver_id, int(vehicle["id"])


def test_inspection_result_derived_from_severity(db: Database) -> None:
    _, vehicle_id = _seed(db)
    clean = record_inspection(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        inspector="pat",
        inspected_on=DAY,
        defects=[("mirror", "minor", "scratched")],
    )
    assert clean["result"] == "pass"
    assert clean["reference"] == "VINSP-000001"
    failed = record_inspection(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal to floor"), ("lights", "major", "one out")],
    )
    assert failed["result"] == "fail"
    assert len(failed["defects"]) == 2
    assert len(list_inspections(db, vehicle_id=vehicle_id)) == 2
    assert len(list_defects(db, status="open", severity="critical")) == 1


def test_critical_defect_gates_until_rectified(db: Database) -> None:
    _, vehicle_id = _seed(db)
    record_inspection(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal to floor")],
    )
    with db.read() as conn, pytest.raises(ConflictError) as excinfo:
        check_vehicle_in_service(conn, vehicle_id)
    assert excinfo.value.code == "vehicle_out_of_service"
    defect = list_defects(db, status="open")[0]
    rectified = rectify_defect(
        db,
        actor="sam",
        defect_id=int(defect["id"]),
        rectified_by="mech",
        rectified_on=DAY,
        notes="new master cylinder",
    )
    assert rectified["status"] == "rectified"
    with db.read() as conn:
        check_vehicle_in_service(conn, vehicle_id)
    with pytest.raises(StateError):
        rectify_defect(db, actor="sam", defect_id=int(defect["id"]), rectified_by="mech")


def test_major_defect_does_not_gate(db: Database) -> None:
    _, vehicle_id = _seed(db)
    record_inspection(
        db,
        actor="sam",
        vehicle_id=vehicle_id,
        inspector="pat",
        inspected_on=DAY,
        defects=[("lights", "major", "one out")],
    )
    with db.read() as conn:
        check_vehicle_in_service(conn, vehicle_id)


def test_licence_gate_opt_in_then_enforced(db: Database) -> None:
    driver_id, vehicle_id = _seed(db)
    with db.read() as conn:
        # No licence record: grandfathered.
        check_driver_licence(conn, driver_id, vehicle_id=vehicle_id, on_date=DAY)
    record_licence(
        db,
        actor="sam",
        member_id=driver_id,
        category="B",
        licence_number="LIC-1",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    with db.read() as conn, pytest.raises(ConflictError) as excinfo:
        check_driver_licence(conn, driver_id, vehicle_id=vehicle_id, on_date=DAY)
    assert excinfo.value.code == "driver_licence_invalid"
    record_licence(
        db,
        actor="sam",
        member_id=driver_id,
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2026, 12, 24),
    )
    with db.read() as conn, pytest.raises(ConflictError):
        check_driver_licence(conn, driver_id, vehicle_id=vehicle_id, on_date=DAY)
    with db.read() as conn:
        check_driver_licence(conn, driver_id, vehicle_id=vehicle_id, on_date=date(2026, 12, 24))
    assert len(list_licences(db, member_id=driver_id)) == 2


def test_licence_duplicate_and_revoke(db: Database) -> None:
    driver_id, _ = _seed(db)
    licence = record_licence(
        db,
        actor="sam",
        member_id=driver_id,
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    with pytest.raises(ConflictError):
        record_licence(
            db,
            actor="sam",
            member_id=driver_id,
            category="C",
            licence_number="LIC-3",
            issued_on=date(2021, 1, 1),
            expires_on=date(2031, 1, 1),
        )
    revoked = revoke_licence(
        db, actor="sam", licence_id=int(licence["id"]), reason="medical suspension"
    )
    assert revoked["status"] == "revoked"
    with pytest.raises(StateError):
        revoke_licence(db, actor="sam", licence_id=int(licence["id"]), reason="again")
    record_licence(
        db,
        actor="sam",
        member_id=driver_id,
        category="C",
        licence_number="LIC-3",
        issued_on=date(2026, 12, 25),
        expires_on=date(2031, 1, 1),
    )


def test_out_of_service_blocks_job_scheduling(db: Database) -> None:
    from standfast.catalogue import create_customer
    from standfast.jobs import schedule_job

    customer = create_customer(db, actor="sam", name="Acme")

    crew = create_crew(db, actor="sam", name="Beta", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor="sam", registration="SF24 BBB", kind="truck")
    record_inspection(
        db,
        actor="sam",
        vehicle_id=int(vehicle["id"]),
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal to floor")],
    )
    with pytest.raises(ConflictError) as excinfo:
        schedule_job(
            db,
            actor="sam",
            kind="deliver",
            scheduled_date=DAY,
            start_time="08:00",
            end_time="10:00",
            customer_id=int(customer["id"]),
            crew_id=int(crew["id"]),
            vehicle_id=int(vehicle["id"]),
        )
    assert excinfo.value.code == "vehicle_out_of_service"
