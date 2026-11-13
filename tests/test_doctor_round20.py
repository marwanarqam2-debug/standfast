"""Doctor checks for webhook and training records."""

from __future__ import annotations

from datetime import date

from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course
from tests.test_webhooks import subscribe

from standfast.doctor import doctor_report
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_courses import schedule_session
from standfast.webhook_sync import queue_test_event

NEW_CHECKS = {
    "webhook_events_not_stuck",
    "webhook_attempts_match_events",
    "training_sessions_within_capacity",
    "training_attended_have_records",
}


def problems(db: Database) -> set[str]:
    report = doctor_report(db)
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_round20_clean(db: Database, actor: str) -> None:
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
    report = doctor_report(db)
    names = {check["name"] for check in report["checks"]}
    assert names >= NEW_CHECKS
    assert not (NEW_CHECKS & problems(db))
    assert len(report["checks"]) == 101


def test_doctor_round20_flags_corruption(db: Database, actor: str) -> None:
    subscription = subscribe(db, actor)
    event = queue_test_event(db, actor=actor, subscription_id=int(subscription["id"]))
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
    waiting = book_member(
        db, actor=actor, session_id=int(session["id"]), member_id=kim, today=TODAY
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE webhook_events SET status = 'delivered',"
            " delivered_at = '2026-01-01T00:00:00+00:00',"
            " created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
            (int(event["id"]),),
        )
        conn.execute(
            "UPDATE training_bookings SET status = 'attended', result = 'pass' WHERE id = ?",
            (int(waiting["id"]),),
        )
    flagged = problems(db)
    assert "webhook_attempts_match_events" in flagged
    assert "training_sessions_within_capacity" in flagged
    assert "training_attended_have_records" in flagged
