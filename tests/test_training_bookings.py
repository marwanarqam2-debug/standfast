"""Training bookings: capacity, waitlist, promotion, clashes."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_training_courses import course

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.training_bookings import book_member, cancel_booking, list_bookings
from standfast.training_courses import schedule_session
from standfast.workforce import create_crew

TODAY = date(2026, 2, 1)


def members(db: Database, actor: str) -> list[int]:
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Jo", "supervisor"), ("Kim", "scaffolder"), ("Lee", "labourer")],
    )
    return [int(m["id"]) for m in crew["members"]]


def session(db: Database, actor: str, capacity: int = 2, **kw: object) -> int:
    course(db, actor)
    row = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=capacity,
        **kw,  # type: ignore[arg-type]
    )
    return int(row["id"])


def test_capacity_waitlist_and_promotion(db: Database, actor: str) -> None:
    jo, kim, lee = members(db, actor)
    session_id = session(db, actor, capacity=2)
    first = book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    book_member(db, actor=actor, session_id=session_id, member_id=kim, today=TODAY)
    third = book_member(db, actor=actor, session_id=session_id, member_id=lee, today=TODAY)
    assert first["status"] == "booked"
    assert third["status"] == "waitlisted" and third["waitlist_position"] == 1
    cancelled = cancel_booking(db, actor=actor, booking_id=int(first["id"]), reason="on a job")
    assert cancelled["status"] == "cancelled"
    assert cancelled["promoted"]["member_name"] == "Lee"
    assert cancelled["promoted"]["status"] == "booked"
    booked = list_bookings(db, session_id=session_id, status="booked")
    assert {b["member_name"] for b in booked} == {"Kim", "Lee"}


def test_duplicate_booking_refused_but_rebook_after_cancel(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    session_id = session(db, actor)
    booking = book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    with pytest.raises(ConflictError) as exc:
        book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    assert exc.value.code == "training_booking_exists"
    cancel_booking(db, actor=actor, booking_id=int(booking["id"]), reason="changed mind")
    again = book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    assert again["status"] == "booked"


def test_past_session_refused(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    session_id = session(db, actor)
    with pytest.raises(ValidationError) as exc:
        book_member(db, actor=actor, session_id=session_id, member_id=jo, today=date(2026, 3, 3))
    assert exc.value.code == "training_session_past"


def test_overlapping_session_clash_named(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    first = session(db, actor)
    book_member(db, actor=actor, session_id=first, member_id=jo, today=TODAY)
    other = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="16:00",
        end_time="18:00",
        capacity=5,
    )
    with pytest.raises(ConflictError) as exc:
        book_member(db, actor=actor, session_id=int(other["id"]), member_id=jo, today=TODAY)
    assert exc.value.code == "training_booking_clash"
    back_to_back = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="17:00",
        end_time="18:00",
        capacity=5,
    )
    booked = book_member(
        db, actor=actor, session_id=int(back_to_back["id"]), member_id=jo, today=TODAY
    )
    assert booked["status"] == "booked"


def test_cancel_waitlisted_does_not_promote(db: Database, actor: str) -> None:
    jo, kim, _ = members(db, actor)
    session_id = session(db, actor, capacity=1)
    book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    waiting = book_member(db, actor=actor, session_id=session_id, member_id=kim, today=TODAY)
    cancelled = cancel_booking(db, actor=actor, booking_id=int(waiting["id"]), reason="no")
    assert cancelled["promoted"] is None
    with pytest.raises(StateError):
        cancel_booking(db, actor=actor, booking_id=int(waiting["id"]), reason="again")
