"""Round-20 entities in the export envelope; secrets never export."""

from __future__ import annotations

from datetime import date

from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course
from tests.test_webhooks import subscribe

from standfast.data_export import export_json
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_courses import schedule_session
from standfast.webhook_sync import queue_test_event


def test_export_webhooks_and_training(db: Database, actor: str) -> None:
    subscription = subscribe(db, actor)
    queue_test_event(db, actor=actor, subscription_id=int(subscription["id"]))
    jo, _, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=2,
    )
    book_member(db, actor=actor, session_id=int(session["id"]), member_id=jo, today=TODAY)

    envelope = export_json(db, actor=actor)
    assert envelope["counts"]["webhook_subscriptions"] == 1
    exported_sub = envelope["entities"]["webhook_subscriptions"][0]
    assert exported_sub["secret_ref"] == "STANDFAST_HOOK_SECRET"
    assert exported_sub["events"][0]["event_type"] == "webhook.test"
    assert exported_sub["events"][0]["attempts"] == []
    exported_course = envelope["entities"]["training_courses"][0]
    assert exported_course["code"] == "WAH-REF"
    assert exported_course["sessions"][0]["bookings"][0]["member_id"] == jo
    # 79 entities before this round, six added.
    assert len(envelope["counts"]) == 107
