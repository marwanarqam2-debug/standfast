"""Training courses and sessions."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.certification_types import install_standard_requirements
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database
from standfast.training_courses import (
    cancel_session,
    create_course,
    get_session,
    list_courses,
    list_sessions,
    schedule_session,
    set_course_status,
)


def course(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "code": "WAH-REF",
        "title": "Working at height refresher",
        "duration_minutes": 480,
    }
    kwargs.update(overrides)
    return create_course(db, **kwargs)


def test_create_course_with_certification_link(db: Database, actor: str) -> None:
    install_standard_requirements(db, actor=actor)
    row = course(db, actor, certification_code="working_at_height", validity_months=36)
    assert row["code"] == "WAH-REF"
    assert row["certification_code"] == "WORKING_AT_HEIGHT"
    assert [c["code"] for c in list_courses(db)] == ["WAH-REF"]
    with pytest.raises(ConflictError):
        course(db, actor)


def test_course_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        course(db, actor, duration_minutes=0)
    with pytest.raises(ValidationError):
        course(db, actor, validity_months=-1)
    with pytest.raises(NotFoundError):
        course(db, actor, certification_code="nope")


def test_schedule_and_list_sessions(db: Database, actor: str) -> None:
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="wah-ref",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=12,
        location="Yard classroom",
    )
    assert session["course_code"] == "WAH-REF"
    assert session["booked_count"] == 0 and session["places_left"] == 12
    assert [s["id"] for s in list_sessions(db, status="scheduled")] == [session["id"]]
    assert list_sessions(db, from_date=date(2026, 3, 3)) == []
    assert get_session(db, int(session["id"]))["bookings"] == []


def test_schedule_validation(db: Database, actor: str) -> None:
    course(db, actor)
    with pytest.raises(ValidationError):
        schedule_session(
            db,
            actor=actor,
            course_code="WAH-REF",
            starts_on=date(2026, 3, 2),
            start_time="17:00",
            end_time="09:00",
            capacity=12,
        )
    with pytest.raises(ValidationError):
        schedule_session(
            db,
            actor=actor,
            course_code="WAH-REF",
            starts_on=date(2026, 3, 2),
            start_time="09:00",
            end_time="17:00",
            capacity=0,
        )
    with pytest.raises(NotFoundError):
        schedule_session(
            db,
            actor=actor,
            course_code="NOPE",
            starts_on=date(2026, 3, 2),
            start_time="09:00",
            end_time="17:00",
            capacity=1,
        )


def test_inactive_course_cannot_schedule(db: Database, actor: str) -> None:
    row = course(db, actor)
    set_course_status(db, actor=actor, course_id=int(row["id"]), status="inactive")
    with pytest.raises(StateError) as exc:
        schedule_session(
            db,
            actor=actor,
            course_code="WAH-REF",
            starts_on=date(2026, 3, 2),
            start_time="09:00",
            end_time="17:00",
            capacity=1,
        )
    assert exc.value.code == "training_course_inactive"
    with pytest.raises(ConflictError):
        set_course_status(db, actor=actor, course_id=int(row["id"]), status="inactive")


def test_cancel_session(db: Database, actor: str) -> None:
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=12,
    )
    cancelled = cancel_session(db, actor=actor, session_id=int(session["id"]), reason="trainer ill")
    assert cancelled["status"] == "cancelled"
    with pytest.raises(StateError):
        cancel_session(db, actor=actor, session_id=int(session["id"]), reason="again")


def test_reschedule_session_and_clash(db: Database, actor: str) -> None:
    from datetime import date

    import pytest
    from tests.test_training_bookings import TODAY, members

    from standfast.errors import ConflictError
    from standfast.training_bookings import book_member
    from standfast.training_courses import reschedule_session

    jo, _, _ = members(db, actor)
    course(db, actor)
    first = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="12:00",
        capacity=5,
    )
    second = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 3),
        start_time="09:00",
        end_time="12:00",
        capacity=5,
    )
    book_member(db, actor=actor, session_id=int(first["id"]), member_id=jo, today=TODAY)
    book_member(db, actor=actor, session_id=int(second["id"]), member_id=jo, today=TODAY)
    with pytest.raises(ConflictError):
        reschedule_session(
            db,
            actor=actor,
            session_id=int(second["id"]),
            starts_on=date(2026, 3, 2),
            start_time="10:00",
            end_time="13:00",
            reason="trainer moved",
        )
    moved = reschedule_session(
        db,
        actor=actor,
        session_id=int(second["id"]),
        starts_on=date(2026, 3, 2),
        start_time="13:00",
        end_time="16:00",
        reason="trainer moved",
    )
    assert moved["starts_on"] == "2026-03-02" and moved["start_time"] == "13:00"
