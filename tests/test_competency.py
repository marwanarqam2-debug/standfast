"""Competency requirements and assessments: matrix, evidence, gaps."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.competency import (
    held_level,
    latest_assessments,
    list_assessments,
    list_requirements,
    record_assessment,
    remove_requirement,
    set_requirement,
)
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database
from standfast.training_courses import create_course
from standfast.workforce import create_crew


def _seed(db: Database) -> int:
    create_course(db, actor="sam", code="TG20", title="TG20 awareness", duration_minutes=240)
    create_course(db, actor="sam", code="FIRST-AID", title="First aid", duration_minutes=360)
    crew = create_crew(
        db, actor="sam", name="Alpha", members=(("Jo", "scaffolder"), ("Pat", "supervisor"))
    )
    return int(crew["members"][0]["id"])


def test_requirement_set_restate_remove(db: Database) -> None:
    _seed(db)
    row = set_requirement(db, actor="sam", role="scaffolder", course_code="TG20", required_level=2)
    assert row["required_level_name"] == "practitioner"
    restated = set_requirement(
        db, actor="sam", role="scaffolder", course_code="TG20", required_level=3
    )
    assert restated["id"] == row["id"]
    assert restated["required_level"] == 3
    assert len(list_requirements(db)) == 1
    assert list_requirements(db, role="supervisor") == []
    removed = remove_requirement(db, actor="sam", requirement_id=int(row["id"]))
    assert removed["course_code"] == "TG20"
    assert list_requirements(db) == []
    with pytest.raises(NotFoundError):
        remove_requirement(db, actor="sam", requirement_id=int(row["id"]))


def test_requirement_validation(db: Database) -> None:
    _seed(db)
    with pytest.raises(ValidationError):
        set_requirement(db, actor="sam", role="manager", course_code="TG20", required_level=2)
    with pytest.raises(ValidationError):
        set_requirement(db, actor="sam", role="scaffolder", course_code="TG20", required_level=4)
    with pytest.raises(NotFoundError):
        set_requirement(db, actor="sam", role="scaffolder", course_code="NOPE", required_level=2)


def test_assessment_latest_wins_and_expiry_lapses(db: Database) -> None:
    member_id = _seed(db)
    record_assessment(
        db,
        actor="sam",
        member_id=member_id,
        course_code="TG20",
        level=3,
        assessed_on=date(2026, 1, 10),
        assessor="pat",
        expires_on=date(2027, 1, 10),
    )
    # A later reassessment at a lower level is the position.
    record_assessment(
        db,
        actor="sam",
        member_id=member_id,
        course_code="TG20",
        level=1,
        assessed_on=date(2026, 6, 1),
        assessor="pat",
        expires_on=date(2026, 12, 1),
    )
    with db.read() as conn:
        latest = latest_assessments(conn, as_of=date(2026, 7, 1))
    course_id = int(list_assessments(db, member_id=member_id)[0]["course_id"])
    assessment = latest[(member_id, course_id)]
    assert held_level(assessment, as_of=date(2026, 7, 1)) == (1, "held")
    # Expiry day itself still holds; the day after holds nothing.
    assert held_level(assessment, as_of=date(2026, 12, 1)) == (1, "held")
    assert held_level(assessment, as_of=date(2026, 12, 2)) == (0, "expired")
    assert held_level(None, as_of=date(2026, 12, 2)) == (0, "missing")


def test_assessment_validation(db: Database) -> None:
    member_id = _seed(db)
    with pytest.raises(ValidationError):
        record_assessment(
            db,
            actor="sam",
            member_id=member_id,
            course_code="TG20",
            level=0,
            assessed_on=date(2026, 1, 10),
            assessor="pat",
        )
    with pytest.raises(ValidationError):
        record_assessment(
            db,
            actor="sam",
            member_id=member_id,
            course_code="TG20",
            level=2,
            assessed_on=date(2026, 1, 10),
            assessor="pat",
            expires_on=date(2026, 1, 9),
        )
    with pytest.raises(NotFoundError):
        record_assessment(
            db,
            actor="sam",
            member_id=999,
            course_code="TG20",
            level=2,
            assessed_on=date(2026, 1, 10),
            assessor="pat",
        )


def test_gap_report_states_and_suggestions(db: Database) -> None:
    from standfast.competency_reports import (
        apply_suggestions,
        booking_suggestions,
        expiry_forecast,
        gap_report,
    )

    member_id = _seed(db)
    set_requirement(db, actor="sam", role="scaffolder", course_code="TG20", required_level=2)
    set_requirement(db, actor="sam", role="supervisor", course_code="FIRST-AID", required_level=1)
    record_assessment(
        db,
        actor="sam",
        member_id=member_id,
        course_code="TG20",
        level=1,
        assessed_on=date(2026, 1, 10),
        assessor="pat",
        expires_on=date(2026, 7, 10),
    )
    report = gap_report(db, as_of=date(2026, 2, 1))
    assert report["cells"] == 2
    assert report["by_state"] == {"met": 0, "below_level": 1, "expired": 0, "missing": 1}
    assert report["met_rate_bp"] == 0
    assert report["gaps_without_booking"] == 2
    # After expiry the same cell reads expired, not below_level.
    later = gap_report(db, as_of=date(2026, 8, 1))
    assert later["by_state"]["expired"] == 1

    forecast = expiry_forecast(db, as_of=date(2026, 2, 1), within_days=365)
    assert forecast["expiring_count"] == 1
    assert forecast["by_month"] == [{"month": "2026-07", "count": 1}]
    # Level 1 held against level 2 required: expiry creates no new
    # gap -- the gap already exists.
    assert forecast["creates_gap_count"] == 0

    suggestions = booking_suggestions(db, as_of=date(2026, 2, 1))
    assert suggestions["course_count"] == 2
    assert suggestions["member_count"] == 2
    applied = apply_suggestions(db, actor="sam", starts_on=date(2026, 3, 2), as_of=date(2026, 2, 1))
    assert applied["session_count"] == 2
    assert all(session["status"] == "draft" for session in applied["sessions"])
    assert all(len(session["booked"]) == 1 for session in applied["sessions"])
    # Booked gaps no longer suggest.
    assert booking_suggestions(db, as_of=date(2026, 2, 1))["course_count"] == 0
    assert gap_report(db, as_of=date(2026, 2, 1))["gaps_without_booking"] == 0
