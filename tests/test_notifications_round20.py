"""Ops reminders for dead webhooks and upcoming training sessions."""

from __future__ import annotations

from datetime import date

from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course
from tests.test_webhook_dispatch import ENV, NOW
from tests.test_webhooks import subscribe

from standfast.notification_generators import run_ops_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.notifications import list_notifications
from standfast.settings import set_setting
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_courses import schedule_session
from standfast.webhook_dispatch import dispatch_webhooks
from standfast.webhook_sync import queue_test_event


def test_templates_now_seventeen(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 45
    assert {"webhook_dead_letter", "training_session_reminder"} <= codes


def test_ops_reminders_dead_letter_and_session(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    subscription = subscribe(db, actor, max_attempts=1)
    queue_test_event(db, actor=actor, subscription_id=int(subscription["id"]))
    dispatch_webhooks(db, actor=actor, now=NOW, transport=lambda *a: (500, "boom"), environ=ENV)
    jo, _, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 2, 5),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
        location="Yard classroom",
    )
    book_member(db, actor=actor, session_id=int(session["id"]), member_id=jo, today=TODAY)

    result = run_ops_reminders(db, actor=actor, as_of=date(2026, 2, 1))
    assert result["queued"] == 2
    again = run_ops_reminders(db, actor=actor, as_of=date(2026, 2, 1))
    assert again["queued"] == 0
    queued = list_notifications(db)
    codes = {row["template_code"] for row in queued}
    assert codes == {"webhook_dead_letter", "training_session_reminder"}
