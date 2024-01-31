"""Webhook delivery report."""

from __future__ import annotations

from datetime import date

from tests.test_webhook_dispatch import ENV, NOW
from tests.test_webhooks import subscribe

from standfast.store import Database
from standfast.webhook_dispatch import dispatch_webhooks
from standfast.webhook_reports import delivery_report
from standfast.webhook_sync import queue_test_event


def test_delivery_report_ratios_and_dead_letters(db: Database, actor: str) -> None:
    row = subscribe(db, actor, max_attempts=1)
    queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    outcomes = iter([(200, "ok"), (500, "boom")])
    dispatch_webhooks(db, actor=actor, now=NOW, transport=lambda *a: next(outcomes), environ=ENV)
    queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    report = delivery_report(db, as_of=date(2027, 2, 1))
    subscription = report["subscriptions"][0]
    assert subscription["delivered"] == 1
    assert subscription["dead"] == 1
    assert subscription["queued"] == 1
    assert subscription["success_basis_points"] == 5000
    assert report["totals"] == {"queued": 1, "delivered": 1, "dead": 1}
    assert report["dead_letters"][0]["last_error"] == "receiver answered HTTP 500"


def test_delivery_report_empty(db: Database) -> None:
    report = delivery_report(db, as_of=date(2026, 2, 1))
    assert report["subscriptions"] == []
    assert report["totals"]["queued"] == 0


def test_oldest_queued_age(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    event = queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    with db.transaction() as conn:
        conn.execute(
            "UPDATE webhook_events SET created_at = ? WHERE id = ?",
            ("2026-01-20T00:00:00+00:00", int(event["id"])),
        )
    report = delivery_report(db, as_of=date(2026, 2, 1))
    assert report["subscriptions"][0]["oldest_queued_days"] == 12
    assert report["subscriptions"][0]["success_basis_points"] is None
