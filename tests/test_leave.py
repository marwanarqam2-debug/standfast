from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.jobs import schedule_job
from standfast.leave import (
    add_exception,
    cancel_leave,
    crew_unavailability,
    decide_leave,
    list_leave,
    remove_exception,
    request_leave,
)
from standfast.leave_reports import availability_calendar
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew

MONDAY = date(2026, 12, 21)


def _crew(db: Database) -> tuple[int, int]:
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(db, actor="sam", crew_id=int(crew["id"]), name="Jo")
    return int(crew["id"]), int(crew["members"][0]["id"])


def test_leave_request_decide_segregation(db: Database) -> None:
    _crew_id, member_id = _crew(db)
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 28),
        ends_on=date(2027, 1, 1),
        reason="break",
    )
    leave_id = int(leave["id"])
    assert leave["status"] == "pending"
    with pytest.raises(ConflictError) as caught:
        decide_leave(db, actor="sam", leave_id=leave_id, approve=True)
    assert caught.value.code == "leave_segregation"
    decided = decide_leave(db, actor="pat", leave_id=leave_id, approve=True)
    assert decided["status"] == "approved"
    assert decided["diary_clashes"] == []
    with pytest.raises(StateError):
        decide_leave(db, actor="pat", leave_id=leave_id, approve=True)
    assert len(list_leave(db, status="approved")) == 1


def test_leave_overlap_and_range(db: Database) -> None:
    _crew_id, member_id = _crew(db)
    with pytest.raises(ValidationError):
        request_leave(
            db,
            actor="sam",
            member_id=member_id,
            kind="holiday",
            starts_on=date(2026, 12, 28),
            ends_on=date(2026, 12, 27),
        )
    request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 28),
        ends_on=date(2026, 12, 30),
    )
    # Touching the boundary day overlaps.
    with pytest.raises(ConflictError) as caught:
        request_leave(
            db,
            actor="sam",
            member_id=member_id,
            kind="sick",
            starts_on=date(2026, 12, 30),
            ends_on=date(2026, 12, 31),
        )
    assert caught.value.code == "leave_overlap"
    # Day after is fine; cancelling frees the range again.
    other = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="sick",
        starts_on=date(2026, 12, 31),
        ends_on=date(2026, 12, 31),
    )
    cancel_leave(db, actor="sam", leave_id=int(other["id"]), reason="recovered")
    request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="sick",
        starts_on=date(2026, 12, 31),
        ends_on=date(2026, 12, 31),
    )


def test_approved_leave_reports_diary_clashes(db: Database) -> None:
    crew_id, member_id = _crew(db)
    customer = create_customer(db, actor="sam", name="Acme")
    job = schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=date(2026, 12, 28),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 28),
        ends_on=date(2026, 12, 29),
    )
    decided = decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    assert [row["reference"] for row in decided["diary_clashes"]] == [job["reference"]]


def test_exceptions_partial_day(db: Database) -> None:
    crew_id, member_id = _crew(db)
    exception = add_exception(
        db,
        actor="sam",
        member_id=member_id,
        exception_date=MONDAY,
        reason="dentist",
        start_time="10:00",
        end_time="11:00",
    )
    with pytest.raises(ConflictError):
        add_exception(
            db,
            actor="sam",
            member_id=member_id,
            exception_date=MONDAY,
            reason="again",
            start_time="10:00",
            end_time="11:00",
        )
    with pytest.raises(ValidationError):
        add_exception(
            db,
            actor="sam",
            member_id=member_id,
            exception_date=MONDAY,
            reason="half",
            start_time="12:00",
        )
    with db.read() as conn:
        overlapping = crew_unavailability(conn, crew_id, MONDAY, "10:30", "12:00")
        back_to_back = crew_unavailability(conn, crew_id, MONDAY, "11:00", "12:00")
        whole_day = crew_unavailability(conn, crew_id, MONDAY)
    assert len(overlapping) == 1 and "dentist" in overlapping[0]["reason"]
    assert back_to_back == []
    assert len(whole_day) == 1
    remove_exception(db, actor="sam", exception_id=int(exception["id"]))
    with db.read() as conn:
        assert crew_unavailability(conn, crew_id, MONDAY) == []


def test_availability_calendar(db: Database) -> None:
    crew_id, member_id = _crew(db)
    crew = add_crew_member(db, actor="sam", crew_id=crew_id, name="Kim")
    assert crew["member_count"] == 2
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 23),
        ends_on=date(2026, 12, 24),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    calendar = availability_calendar(db, crew_id=crew_id, week_start=MONDAY)
    assert calendar["crew_name"] == "Alpha"
    by_date = {day["date"]: day for day in calendar["days"]}
    assert by_date["2026-12-21"]["available_member_count"] == 2
    assert by_date["2026-12-23"]["available_member_count"] == 1
    assert by_date["2026-12-23"]["unavailable"][0]["member_name"] == "Jo"
    with pytest.raises(ValidationError):
        availability_calendar(db, crew_id=crew_id, week_start=date(2026, 12, 22))


def test_leave_blocks_job_scheduling_and_reschedule(db: Database) -> None:
    from standfast.jobs import reschedule_job

    crew_id, member_id = _crew(db)
    customer = create_customer(db, actor="sam", name="Acme")
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 23),
        ends_on=date(2026, 12, 24),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    with pytest.raises(ConflictError) as caught:
        schedule_job(
            db,
            actor="sam",
            kind="deliver",
            scheduled_date=date(2026, 12, 23),
            start_time="08:00",
            end_time="10:00",
            customer_id=int(customer["id"]),
            crew_id=crew_id,
        )
    assert caught.value.code == "crew_member_unavailable"
    assert "Jo" in str(caught.value)
    job = schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    with pytest.raises(ConflictError):
        reschedule_job(
            db,
            actor="sam",
            job_id=int(job["id"]),
            scheduled_date=date(2026, 12, 24),
            start_time="08:00",
            end_time="10:00",
        )
    # Pending (unapproved) leave does not block.
    add_crew_member(db, actor="sam", crew_id=crew_id, name="Kim")
    kim_leave = request_leave(
        db,
        actor="sam",
        member_id=2,
        kind="holiday",
        starts_on=date(2026, 12, 22),
        ends_on=date(2026, 12, 22),
    )
    assert kim_leave["status"] == "pending"
    schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=date(2026, 12, 22),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )


def test_exception_window_blocks_only_overlap(db: Database) -> None:
    crew_id, member_id = _crew(db)
    customer = create_customer(db, actor="sam", name="Acme")
    add_exception(
        db,
        actor="sam",
        member_id=member_id,
        exception_date=MONDAY,
        reason="dentist",
        start_time="10:00",
        end_time="11:00",
    )
    with pytest.raises(ConflictError):
        schedule_job(
            db,
            actor="sam",
            kind="deliver",
            scheduled_date=MONDAY,
            start_time="10:30",
            end_time="12:00",
            customer_id=int(customer["id"]),
            crew_id=crew_id,
        )
    # Back-to-back after the exception is fine.
    schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="11:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )


def test_leave_balance_clips_to_year(db: Database) -> None:
    from standfast.leave_reports import leave_balance_report

    _crew_id, member_id = _crew(db)
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 30),
        ends_on=date(2027, 1, 2),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="sick",
        starts_on=date(2026, 6, 1),
        ends_on=date(2026, 6, 2),
    )
    rows_2026 = leave_balance_report(db, year=2026)
    assert rows_2026[0]["approved_days_by_kind"] == {"holiday": 2}
    assert rows_2026[0]["approved_days"] == 2
    assert rows_2026[0]["pending_days"] == 2
    rows_2027 = leave_balance_report(db, year=2027)
    assert rows_2027[0]["approved_days"] == 2
    assert rows_2027[0]["pending_days"] == 0


def test_exception_overlap_refused_back_to_back_ok(db: Database) -> None:
    from standfast.leave import add_exception

    _crew_id, member_id = _crew(db)
    add_exception(
        db,
        actor="sam",
        member_id=member_id,
        exception_date=date(2026, 12, 21),
        reason="dentist",
        start_time="09:00",
        end_time="10:00",
    )
    with pytest.raises(ConflictError):
        add_exception(
            db,
            actor="sam",
            member_id=member_id,
            exception_date=date(2026, 12, 21),
            reason="overlap",
            start_time="09:30",
            end_time="10:30",
        )
    # Back-to-back is fine; all-day over a timed window is not.
    add_exception(
        db,
        actor="sam",
        member_id=member_id,
        exception_date=date(2026, 12, 21),
        reason="school run",
        start_time="10:00",
        end_time="11:00",
    )
    with pytest.raises(ConflictError):
        add_exception(
            db,
            actor="sam",
            member_id=member_id,
            exception_date=date(2026, 12, 21),
            reason="all day",
        )
