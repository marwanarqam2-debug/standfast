"""Draft training sessions: plan a cohort, publish to confirm."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from tests.test_training_bookings import members
from tests.test_training_courses import course

from standfast.errors import StateError, ValidationError
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_completion import complete_session
from standfast.training_courses import (
    cancel_session,
    get_session,
    list_sessions,
    publish_session,
    schedule_session,
)


def _draft(db: Database, actor: str, starts_on: date) -> int:
    course(db, actor)
    row = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=starts_on,
        start_time="09:00",
        end_time="17:00",
        capacity=4,
        draft=True,
    )
    assert row["status"] == "draft"
    return int(row["id"])


def test_draft_book_publish_complete(db: Database, actor: str) -> None:
    jo, _kim, _lee = members(db, actor)
    session_id = _draft(db, actor, date.today() + timedelta(days=30))
    booking = book_member(db, actor=actor, session_id=session_id, member_id=jo)
    assert booking["status"] == "booked"
    # A draft cannot complete: no training records from a plan.
    with pytest.raises(StateError):
        complete_session(db, actor=actor, session_id=session_id, results={jo: "pass"})
    published = publish_session(db, actor=actor, session_id=session_id)
    assert published["status"] == "scheduled"
    assert get_session(db, session_id)["bookings"][0]["member_id"] == jo
    with pytest.raises(StateError):
        publish_session(db, actor=actor, session_id=session_id)


def test_draft_past_date_refuses_publish_and_cancels(db: Database, actor: str) -> None:
    session_id = _draft(db, actor, date.today() - timedelta(days=1))
    with pytest.raises(ValidationError):
        publish_session(db, actor=actor, session_id=session_id)
    cancelled = cancel_session(db, actor=actor, session_id=session_id, reason="no longer needed")
    assert cancelled["status"] == "cancelled"
    assert [row["id"] for row in list_sessions(db, status="draft")] == []
