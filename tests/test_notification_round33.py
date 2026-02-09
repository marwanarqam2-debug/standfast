"""Round-33 reminders: competency expiry and yard-audit actions."""

from __future__ import annotations

from datetime import date

from standfast.competency import record_assessment, set_requirement
from standfast.notification_operations import (
    run_competency_reminders,
    run_yard_audit_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database
from standfast.training_courses import create_course
from standfast.workforce import create_crew
from standfast.yard_audits import answer_item, get_audit, schedule_audit, start_audit
from standfast.yards import create_yard


def test_templates_installed(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 45
    assert {"competency_expiry", "yard_audit_action_overdue"} <= codes


def test_competency_expiry_reminder_idempotent(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    create_course(db, actor=actor, code="TG20", title="TG20", duration_minutes=240)
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Jo", "scaffolder")])
    member_id = int(crew["members"][0]["id"])
    set_requirement(db, actor=actor, role="scaffolder", course_code="TG20", required_level=2)
    record_assessment(
        db,
        actor=actor,
        member_id=member_id,
        course_code="TG20",
        level=2,
        assessed_on=date(2025, 3, 1),
        assessor="pat",
        expires_on=date(2026, 3, 1),
    )
    first = run_competency_reminders(db, actor=actor, as_of=date(2026, 2, 1))
    assert first["queued"] == 1
    second = run_competency_reminders(db, actor=actor, as_of=date(2026, 2, 1))
    assert second["queued"] == 0


def test_yard_audit_action_reminder_idempotent(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    yard = create_yard(db, actor=actor, name="North")
    audit = schedule_audit(
        db,
        actor=actor,
        yard_id=int(yard["id"]),
        auditor="pat",
        scheduled_on=date(2026, 2, 1),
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
        action_due_on=date(2026, 2, 3),
    )
    first = run_yard_audit_reminders(db, actor=actor, as_of=date(2026, 2, 10))
    assert first["queued"] == 1
    second = run_yard_audit_reminders(db, actor=actor, as_of=date(2026, 2, 10))
    assert second["queued"] == 0
