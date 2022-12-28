from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.leave import (
    add_exception,
    cancel_leave,
    decide_leave,
    list_exceptions,
    list_leave,
    remove_exception,
    request_leave,
)
from standfast.leave_reports import availability_calendar
from standfast.planner import find_slot, suggest_crews
from standfast.store import Database
from standfast.timesheets import (
    add_entry,
    create_timesheet,
    get_timesheet,
    list_timesheets,
)
from standfast.transfers import (
    create_transfer,
    declare_transfer_variance,
    dispatch_transfer,
    get_transfer,
    list_transfers,
    receive_transfer,
)
from standfast.workforce import add_crew_member, create_crew, create_vehicle, set_member_rate
from standfast.yards import create_location, create_yard

MONDAY = date(2026, 12, 21)


def _member(db: Database, rate: int = 2400) -> tuple[int, int]:
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=rate
    )
    return int(crew["id"]), int(crew["members"][0]["id"])


def test_timesheet_unknowns_and_filters(db: Database) -> None:
    crew_id, member_id = _member(db)
    with pytest.raises(NotFoundError):
        get_timesheet(db, 999)
    with pytest.raises(NotFoundError):
        create_timesheet(db, actor="sam", member_id=999, week_start=MONDAY)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    assert list_timesheets(db, member_id=member_id, status="draft")[0]["id"] == sheet["id"]
    assert list_timesheets(db, week_start=MONDAY)[0]["id"] == sheet["id"]
    with pytest.raises(ValidationError):
        list_timesheets(db, status="bogus")
    with pytest.raises(ValidationError):
        add_entry(
            db,
            actor="sam",
            timesheet_id=int(sheet["id"]),
            entry_date=MONDAY,
            minutes=0,
        )
    with pytest.raises(ValidationError):
        add_entry(
            db,
            actor="sam",
            timesheet_id=int(sheet["id"]),
            entry_date=MONDAY,
            minutes=10,
            kind="bogus",
        )
    with pytest.raises(NotFoundError):
        add_entry(
            db,
            actor="sam",
            timesheet_id=int(sheet["id"]),
            entry_date=MONDAY,
            minutes=10,
            job_id=999,
        )
    assert crew_id == 1


def test_explicit_overtime_and_training_split(db: Database) -> None:
    _crew_id, member_id = _member(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    sheet = add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=MONDAY,
        minutes=60,
        kind="overtime",
    )
    assert sheet["minutes_by_kind"] == {"overtime": 60}
    assert sheet["total_cost_cents"] == 3600
    # Training beyond threshold: 420 worked so far? No: overtime counts
    # as worked, so 480-60=420 training at standard, rest overtime.
    sheet = add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=MONDAY,
        minutes=480,
        kind="training",
    )
    assert sheet["minutes_by_kind"]["training"] == 420
    assert sheet["minutes_by_kind"]["overtime"] == 120


def test_leave_unknowns_and_reject(db: Database) -> None:
    _crew_id, member_id = _member(db)
    with pytest.raises(NotFoundError):
        decide_leave(db, actor="pat", leave_id=999, approve=True)
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="unpaid",
        starts_on=MONDAY,
        ends_on=MONDAY,
    )
    decided = decide_leave(
        db, actor="pat", leave_id=int(leave["id"]), approve=False, reason="too busy"
    )
    assert decided["status"] == "rejected"
    assert decided["diary_clashes"] == []
    with pytest.raises(StateError):
        cancel_leave(db, actor="sam", leave_id=int(leave["id"]), reason="x")
    assert list_leave(db, member_id=member_id, date_from=MONDAY, date_to=MONDAY)
    with pytest.raises(NotFoundError):
        remove_exception(db, actor="sam", exception_id=999)
    exception = add_exception(
        db, actor="sam", member_id=member_id, exception_date=MONDAY, reason="jury"
    )
    assert list_exceptions(db, member_id=member_id, date_from=MONDAY)
    remove_exception(db, actor="sam", exception_id=int(exception["id"]))
    with pytest.raises(NotFoundError):
        availability_calendar(db, crew_id=999, week_start=MONDAY)


def test_planner_vehicle_blocker_and_no_crews(db: Database) -> None:
    slot = find_slot(
        db,
        kind="deliver",
        duration_minutes=60,
        window_from=MONDAY,
        window_to=MONDAY,
    )
    assert slot["found"] is False
    assert "no crew available" in slot["blocked_days"][0]["blockers"][0]
    _crew_id, _member_id = _member(db)
    vehicle = create_vehicle(db, actor="sam", registration="AB12 CDE", payload_kg=100)
    customer = create_customer(db, actor="sam", name="Acme")
    from standfast.jobs import schedule_job

    schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="07:00",
        end_time="17:00",
        customer_id=int(customer["id"]),
        vehicle_id=int(vehicle["id"]),
    )
    slot = find_slot(
        db,
        kind="deliver",
        duration_minutes=60,
        window_from=MONDAY,
        window_to=MONDAY,
        vehicle_id=int(vehicle["id"]),
    )
    assert slot["found"] is False
    assert any("vehicle" in blocker for blocker in slot["blocked_days"][0]["blockers"])
    result = suggest_crews(
        db,
        kind="deliver",
        on_date=MONDAY,
        start_time="08:00",
        end_time="09:00",
        min_members=5,
    )
    assert result["suggested"] == []
    assert result["rejected"][0]["reasons"]


def test_transfer_unknowns_and_variance_cap(db: Database) -> None:
    north = create_yard(db, actor="sam", name="North")
    south = create_yard(db, actor="sam", name="South")
    bay = create_location(db, actor="sam", yard_id=int(north["id"]), code="A1")
    from standfast.catalogue import create_component
    from standfast.yard_stock import put_away

    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=100,
    )
    put_away(db, actor="sam", sku="TUBE-1", location_id=int(bay["id"]), quantity=10)
    with pytest.raises(ValidationError):
        create_transfer(
            db,
            actor="sam",
            from_yard_id=int(north["id"]),
            to_yard_id=int(south["id"]),
            lines=[],
        )
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=int(north["id"]),
        to_yard_id=int(south["id"]),
        lines=[("TUBE-1", int(bay["id"]), 10, "serviceable")],
    )
    order_id = int(order["id"])
    line_id = int(order["lines"][0]["id"])
    dispatch_transfer(db, actor="sam", order_id=order_id)
    with pytest.raises(ConflictError) as caught:
        declare_transfer_variance(
            db,
            actor="sam",
            order_id=order_id,
            line_id=line_id,
            quantity=11,
            reason="lost",
        )
    assert caught.value.code == "transfer_variance_exceeds_transit"
    with pytest.raises(NotFoundError):
        receive_transfer(
            db,
            actor="sam",
            order_id=order_id,
            line_id=999,
            location_id=int(bay["id"]),
            quantity=1,
        )
    with pytest.raises(NotFoundError):
        get_transfer(db, 999)
    assert list_transfers(db, from_yard_id=int(north["id"]))[0]["id"] == order_id
    assert list_transfers(db, to_yard_id=int(south["id"]))[0]["id"] == order_id
    _crew_id, member_id = _member(db)
    with pytest.raises(ValidationError):
        set_member_rate(
            db,
            actor="sam",
            member_id=member_id,
            hourly_rate_cents=100,
            overtime_multiplier_bp=99999,
        )
