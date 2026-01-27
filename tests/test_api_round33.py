"""API methods for competency and yard audits."""

from __future__ import annotations

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.store import Database
from standfast.training_courses import create_course
from standfast.workforce import create_crew
from standfast.yards import create_yard

NAMES = (
    "competency.requirement_set",
    "competency.requirements",
    "competency.requirement_remove",
    "competency.assess",
    "competency.assessments",
    "competency.gaps",
    "competency.expiry",
    "competency.suggestions",
    "competency.apply_suggestions",
    "yard_audit.schedule",
    "yard_audit.list",
    "yard_audit.get",
    "yard_audit.start",
    "yard_audit.item_add",
    "yard_audit.item_answer",
    "yard_audit.action_complete",
    "yard_audit.action_verify",
    "yard_audit.complete",
    "yard_audit.cancel",
    "yard_audit.actions",
    "yard_audit.trend",
    "yard_audit.summary",
)


def test_round33_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in NAMES:
        assert name in methods, name
    assert methods["competency.assess"]["mutating"] is True
    assert methods["competency.gaps"]["mutating"] is False
    assert methods["yard_audit.complete"]["mutating"] is True
    assert methods["yard_audit.trend"]["mutating"] is False


def test_competency_api(db: Database, actor: str) -> None:
    create_course(db, actor=actor, code="TG20", title="TG20", duration_minutes=240)
    create_crew(db, actor=actor, name="Alpha", members=(("Jo", "scaffolder"),))
    status, envelope = rpc(
        db,
        "competency.requirement_set",
        {"role": "scaffolder", "course_code": "TG20", "required_level": 2},
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "competency.gaps", {"as_of": "2026-02-01"})
    assert status == 200, envelope
    assert envelope["result"]["gap_count"] == 1


def test_yard_audit_api(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North")
    status, envelope = rpc(
        db,
        "yard_audit.schedule",
        {"yard_id": yard["id"], "auditor": "pat", "scheduled_on": "2026-03-02"},
    )
    assert status == 200, envelope
    audit_id = envelope["result"]["id"]
    status, envelope = rpc(db, "yard_audit.get", {"id": audit_id})
    assert status == 200, envelope
    assert envelope["result"]["item_count"] == 10
    status, envelope = rpc(db, "yard_audit.summary", {})
    assert status == 200, envelope
    assert envelope["result"]["audits_by_status"]["scheduled"] == 1
