"""Round-33 documents: competency statement and yard audit."""

from __future__ import annotations

from datetime import date

from standfast.competency import record_assessment, set_requirement
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import (
    competency_statement_document,
    yard_audit_document,
)
from standfast.store import Database
from standfast.training_courses import create_course
from standfast.workforce import create_crew
from standfast.yard_audits import schedule_audit
from standfast.yards import create_yard


def test_document_kinds(db: Database) -> None:
    assert len(DOCUMENT_KINDS) == 38
    assert {"competency_statement", "yard_audit"} <= set(DOCUMENT_KINDS)


def test_competency_statement(db: Database, actor: str) -> None:
    create_course(db, actor=actor, code="TG20", title="TG20", duration_minutes=240)
    crew = create_crew(db, actor=actor, name="Alpha", members=(("Jo", "scaffolder"),))
    member_id = int(crew["members"][0]["id"])
    set_requirement(db, actor=actor, role="scaffolder", course_code="TG20", required_level=2)
    record_assessment(
        db,
        actor=actor,
        member_id=member_id,
        course_code="TG20",
        level=1,
        assessed_on=date(2026, 1, 5),
        assessor="pat",
    )
    document = competency_statement_document(db, member_id, issued_on=date(2026, 2, 1))
    text = render_document(document, format="text")
    assert "Competency statement: Jo (scaffolder)" in text
    assert "below_level" in text
    assert "awareness" in text


def test_yard_audit_document(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North yard")
    audit = schedule_audit(
        db, actor=actor, yard_id=int(yard["id"]), auditor="pat", scheduled_on=date(2026, 3, 2)
    )
    document = yard_audit_document(db, int(audit["id"]), issued_on=date(2026, 3, 2))
    text = render_document(document, format="text")
    assert "Yard audit" in text
    assert "North yard" in text
    assert "fire_exits" in text
