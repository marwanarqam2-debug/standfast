"""Metrics sections for webhooks and training."""

from __future__ import annotations

from datetime import date

from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course
from tests.test_webhooks import subscribe

from standfast.analytics.metrics import collect_metrics
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_courses import schedule_session
from standfast.webhook_sync import queue_test_event


def test_metrics_round20_sections(db: Database, actor: str) -> None:
    subscription = subscribe(db, actor)
    queue_test_event(db, actor=actor, subscription_id=int(subscription["id"]))
    jo, kim, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=1,
    )
    book_member(db, actor=actor, session_id=int(session["id"]), member_id=jo, today=TODAY)
    book_member(db, actor=actor, session_id=int(session["id"]), member_id=kim, today=TODAY)
    metrics = collect_metrics(db, as_of=date(2026, 2, 1))
    assert metrics["webhooks"]["by_status"]["queued"] == 1
    assert metrics["webhooks"]["active_subscriptions"] == 1
    assert metrics["training"]["by_status"]["booked"] == 1
    assert metrics["training"]["waitlisted"] == 1
    assert metrics["training"]["upcoming_sessions"] == 1
    assert metrics["training"]["active_courses"] == 1
