"""Derived obligations from competency expiries and yard-audit actions."""

from __future__ import annotations

from datetime import date

from standfast.competency import record_assessment
from standfast.compliance import list_obligations
from standfast.compliance_derived import sync_derived_obligations
from standfast.store import Database
from standfast.training_courses import create_course
from standfast.workforce import create_crew
from standfast.yard_audits import answer_item, get_audit, schedule_audit, start_audit
from standfast.yards import create_yard


def test_competency_and_yard_action_obligations(db: Database, actor: str) -> None:
    create_course(db, actor=actor, code="TG20", title="TG20", duration_minutes=240)
    crew = create_crew(db, actor=actor, name="Alpha", members=(("Jo", "scaffolder"),))
    member_id = int(crew["members"][0]["id"])
    record_assessment(
        db,
        actor=actor,
        member_id=member_id,
        course_code="TG20",
        level=2,
        assessed_on=date(2026, 1, 5),
        assessor="pat",
        expires_on=date(2027, 1, 5),
    )
    yard = create_yard(db, actor=actor, name="North")
    audit = schedule_audit(
        db, actor=actor, yard_id=int(yard["id"]), auditor="pat", scheduled_on=date(2026, 2, 1)
    )
    start_audit(db, actor=actor, audit_id=int(audit["id"]), started_on=date(2026, 2, 1))
    item = get_audit(db, audit_id=int(audit["id"]))["items"][0]
    answer_item(
        db,
        actor=actor,
        item_id=int(item["id"]),
        outcome="fail",
        hazard="blocked walkway",
        action_owner="sam",
        action_due_on=date(2026, 2, 10),
    )
    first = sync_derived_obligations(db, actor=actor)
    assert first["created"] == 2
    titles = {row["title"] for row in list_obligations(db, as_of=date(2026, 2, 2))}
    assert "Reassess TG20 competency for Jo" in titles
    assert any(title.startswith("Yard audit action due:") for title in titles)
    second = sync_derived_obligations(db, actor=actor)
    assert second["created"] == 0
    assert second["unchanged"] == 2
