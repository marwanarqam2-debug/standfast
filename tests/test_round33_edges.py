"""Round-33 edges: skipped cohorts, filters, locked items, empty walks."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.competency import list_requirements, set_requirement
from standfast.competency_reports import apply_suggestions, expiry_forecast
from standfast.documents.governance import competency_statement_document
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.store import Database
from standfast.training_courses import create_course, set_course_status
from standfast.workforce import create_crew
from standfast.yard_audits import (
    answer_item,
    complete_action,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
    verify_action,
)
from standfast.yards import create_yard


def _member(db: Database, actor: str) -> int:
    course = create_course(db, actor=actor, code="TG20", title="TG20", duration_minutes=240)
    _member.course_id = int(course["id"])  # type: ignore[attr-defined]
    crew = create_crew(db, actor=actor, name="Alpha", members=(("Jo", "scaffolder"),))
    return int(crew["members"][0]["id"])


def test_apply_suggestions_skips_inactive_course(db: Database, actor: str) -> None:
    _member(db, actor)
    set_requirement(db, actor=actor, role="scaffolder", course_code="TG20", required_level=2)
    set_course_status(db, actor=actor, course_id=_member.course_id, status="inactive")  # type: ignore[attr-defined]
    result = apply_suggestions(db, actor=actor, starts_on=date(2026, 3, 2), as_of=date(2026, 2, 1))
    assert result["sessions"][0]["status"] == "skipped"
    assert result["sessions"][0]["session_id"] is None
    assert result["sessions"][0]["skipped"][0]["member_name"] == "Jo"


def test_requirement_filters_and_expiry_validation(db: Database, actor: str) -> None:
    _member(db, actor)
    set_requirement(db, actor=actor, role="scaffolder", course_code="TG20", required_level=2)
    assert len(list_requirements(db, role="scaffolder")) == 1
    assert len(list_requirements(db, course_code="TG20")) == 1
    assert list_requirements(db, role="driver") == []
    with pytest.raises(ValidationError):
        expiry_forecast(db, as_of=date(2026, 2, 1), within_days=-1)


def test_competency_statement_without_cells(db: Database, actor: str) -> None:
    member_id = _member(db, actor)
    document = competency_statement_document(db, member_id, issued_on=date(2026, 2, 1))
    assert document["party"]["name"] == "Jo"
    with pytest.raises(NotFoundError):
        competency_statement_document(db, 999, issued_on=date(2026, 2, 1))


def test_yard_audit_edges(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North")
    audit = schedule_audit(
        db, actor=actor, yard_id=int(yard["id"]), auditor="pat", scheduled_on=date(2026, 2, 1)
    )
    assert len(list_audits(db, yard_id=int(yard["id"]), status="scheduled")) == 1
    assert list_audits(db, status="completed") == []
    start_audit(db, actor=actor, audit_id=int(audit["id"]), started_on=date(2026, 2, 1))
    item = get_audit(db, audit_id=int(audit["id"]))["items"][0]
    with pytest.raises(ValidationError):
        answer_item(db, actor=actor, item_id=int(item["id"]), outcome="fail", action_owner="sam")
    with pytest.raises(ValidationError):
        answer_item(
            db,
            actor=actor,
            item_id=int(item["id"]),
            outcome="pass",
            action_owner="sam",
            action_due_on=date(2026, 2, 10),
        )
    answer_item(
        db,
        actor=actor,
        item_id=int(item["id"]),
        outcome="fail",
        hazard="blocked walkway",
        action_owner="sam",
        action_due_on=date(2026, 2, 10),
    )
    with pytest.raises(StateError):
        verify_action(db, actor="kim", item_id=int(item["id"]), verified_on=date(2026, 2, 5))
    complete_action(db, actor=actor, item_id=int(item["id"]), completed_on=date(2026, 2, 5))
    with pytest.raises(StateError):
        complete_action(db, actor=actor, item_id=int(item["id"]), completed_on=date(2026, 2, 6))
    with pytest.raises(StateError):
        answer_item(db, actor=actor, item_id=int(item["id"]), outcome="pass")
    with pytest.raises(StateError):
        complete_audit(db, actor=actor, audit_id=int(audit["id"]), completed_on=date(2026, 2, 6))


def test_empty_checklist_audit_cannot_complete(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="South")
    audit = schedule_audit(
        db,
        actor=actor,
        yard_id=int(yard["id"]),
        auditor="pat",
        scheduled_on=date(2026, 2, 1),
        empty_checklist=True,
    )
    start_audit(db, actor=actor, audit_id=int(audit["id"]), started_on=date(2026, 2, 1))
    with pytest.raises(StateError):
        complete_audit(db, actor=actor, audit_id=int(audit["id"]), completed_on=date(2026, 2, 1))
