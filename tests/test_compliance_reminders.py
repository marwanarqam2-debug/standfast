"""Compliance due reminders via the ops reminder generator."""

from __future__ import annotations

from datetime import date

from standfast.compliance import create_obligation
from standfast.notification_generators import run_ops_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.notifications import list_notifications
from standfast.settings import set_setting
from standfast.store import Database

AS_OF = date(2026, 12, 25)


def test_templates_now_eighteen(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 38
    assert "compliance_due" in codes


def test_compliance_reminders_queue_once(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Plant cover",
        owner="ops",
        due_on=date(2026, 12, 20),
        as_of=AS_OF,
    )
    create_obligation(
        db,
        actor=actor,
        kind="policy_review",
        title="Far review",
        owner="safety",
        due_on=date(2027, 6, 1),
        warning_days=30,
        as_of=AS_OF,
    )
    result = run_ops_reminders(db, actor=actor, as_of=AS_OF)
    assert result["queued"] == 1
    again = run_ops_reminders(db, actor=actor, as_of=AS_OF)
    assert again["queued"] == 0
    queued = list_notifications(db)
    assert [row["template_code"] for row in queued] == ["compliance_due"]
