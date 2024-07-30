"""Coverage for fleet/request paths the main suites missed."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.delivery_driver import check_driver
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.fleet import (
    get_inspection,
    link_defect_maintenance,
    list_defects,
    list_inspections,
    list_licences,
    open_defects,
    record_inspection,
    record_licence,
    rectify_defect,
)
from standfast.maintenance import create_maintenance_schedule
from standfast.requests import convert_request, create_request, request_counts
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def test_defect_link_and_listing(db: Database, actor: str) -> None:
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    other = create_vehicle(db, actor=actor, registration="SF24 BBB", kind="van")
    inspection = record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        odometer_km=12345,
        defects=[("brakes", "critical", "pedal")],
    )
    assert get_inspection(db, inspection["id"])["result"] == "fail"
    assert len(list_inspections(db, vehicle_id=vehicle["id"], result="fail")) == 1
    assert list_inspections(db, result="pass") == []
    with db.read() as conn:
        assert len(open_defects(conn, vehicle["id"])) == 1
    defect_id = inspection["defects"][0]["id"]
    schedule = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="brakes",
        vehicle_id=vehicle["id"],
        interval_days=90,
        last_done_on=date(2026, 10, 1),
    )
    wrong = create_maintenance_schedule(
        db,
        actor=actor,
        service_kind="brakes",
        vehicle_id=other["id"],
        interval_days=90,
        last_done_on=date(2026, 10, 1),
    )
    with pytest.raises(ValidationError) as raised:
        link_defect_maintenance(
            db,
            actor=actor,
            defect_id=defect_id,
            maintenance_schedule_id=wrong["id"],
        )
    assert raised.value.code == "maintenance_vehicle_mismatch"
    with pytest.raises(NotFoundError):
        link_defect_maintenance(db, actor=actor, defect_id=defect_id, maintenance_schedule_id=999)
    linked = link_defect_maintenance(
        db,
        actor=actor,
        defect_id=defect_id,
        maintenance_schedule_id=schedule["id"],
    )
    assert linked["maintenance_schedule_id"] == schedule["id"]
    assert len(list_defects(db, vehicle_id=vehicle["id"], status="open", severity="critical")) == 1
    rectify_defect(db, actor=actor, defect_id=defect_id, rectified_by="mech", rectified_on=DAY)
    with pytest.raises(StateError):
        link_defect_maintenance(
            db,
            actor=actor,
            defect_id=defect_id,
            maintenance_schedule_id=schedule["id"],
        )


def test_licence_listing_and_unknown_member(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    assert len(list_licences(db, member_id=crew["members"][0]["id"], status="active")) == 1
    with pytest.raises(NotFoundError):
        record_licence(
            db,
            actor=actor,
            member_id=999,
            category="C",
            licence_number="X",
            issued_on=date(2020, 1, 1),
            expires_on=date(2030, 1, 1),
        )


def test_check_driver_rejects_non_driver_and_unknown(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Jo Mercer", "supervisor")])
    with db.read() as conn:
        assert check_driver(conn, None) is None
        with pytest.raises(NotFoundError):
            check_driver(conn, 999)
        with pytest.raises(ConflictError) as raised:
            check_driver(conn, crew["members"][0]["id"])
    assert raised.value.code == "driver_role_invalid"


def test_request_counts_and_convert_guards(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    request = create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Fix",
        requested_on=DAY,
    )
    with db.read() as conn:
        counts = request_counts(conn)
    assert counts["total"] == 1
    assert counts["open_count"] == 1
    with pytest.raises(ValidationError) as raised:
        convert_request(
            db,
            actor=actor,
            request_id=request["id"],
            scheduled_date=date(2026, 12, 28),
            job_kind="collect",
        )
    assert raised.value.code == "request_job_kind_mismatch"
    convert_request(
        db,
        actor=actor,
        request_id=request["id"],
        scheduled_date=date(2026, 12, 28),
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE service_requests SET status = 'triaged' WHERE id = ?",
            (request["id"],),
        )
    with pytest.raises(StateError) as raised:
        convert_request(
            db,
            actor=actor,
            request_id=request["id"],
            scheduled_date=date(2026, 12, 29),
        )
    assert raised.value.code == "request_already_converted"
