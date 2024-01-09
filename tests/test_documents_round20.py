"""Training attendance document."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course

from standfast.documents.core import render_text
from standfast.documents.operations import training_attendance_document
from standfast.errors import StateError
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_completion import complete_session
from standfast.training_courses import schedule_session


def test_training_attendance_document(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
        location="Yard classroom",
    )
    session_id = int(session["id"])
    with pytest.raises(StateError):
        training_attendance_document(db, session_id)
    book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    complete_session(db, actor=actor, session_id=session_id, results={jo: "pass"})
    document = training_attendance_document(db, session_id)
    assert document["kind"] == "training_attendance"
    text = render_text(document)
    assert "Training Attendance Sheet" in text
    assert "Jo" in text and "pass" in text
