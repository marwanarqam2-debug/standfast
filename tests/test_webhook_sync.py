"""Webhook sync: audit-derived events, exactly once."""

from __future__ import annotations

from datetime import date

from tests.test_webhooks import subscribe

from standfast.catalogue import create_customer
from standfast.hires import create_hire
from standfast.store import Database
from standfast.webhook_sync import get_event, list_events, queue_test_event, sync_webhooks
from standfast.webhooks import set_subscription_status


def make_hire(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 1),
        expected_end_date=date(2026, 2, 15),
    )
    return int(hire["id"])


def test_sync_queues_subscribed_actions_only(db: Database, actor: str) -> None:
    subscribe(db, actor)
    hire_id = make_hire(db, actor)
    report = sync_webhooks(db, actor=actor)
    assert report["queued"] == 1
    events = list_events(db)
    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "hire.created"
    assert event["entity_id"] == hire_id
    assert event["payload"]["event"] == "hire.created"
    assert event["payload"]["entity"] == {"type": "hire", "id": hire_id}
    assert event["payload"]["actor"] == actor
    assert event["status"] == "queued"


def test_sync_is_idempotent_and_watermark_advances(db: Database, actor: str) -> None:
    subscribe(db, actor)
    make_hire(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 1
    assert sync_webhooks(db, actor=actor)["queued"] == 0
    make_hire(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 1
    assert len(list_events(db)) == 2


def test_history_before_subscription_not_replayed(db: Database, actor: str) -> None:
    make_hire(db, actor)
    subscribe(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 0


def test_paused_subscription_misses_events(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    set_subscription_status(db, actor=actor, subscription_id=int(row["id"]), status="paused")
    make_hire(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 0
    set_subscription_status(db, actor=actor, subscription_id=int(row["id"]), status="active")
    assert sync_webhooks(db, actor=actor)["queued"] == 0
    make_hire(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 1


def test_unsubscribed_event_type_not_queued(db: Database, actor: str) -> None:
    subscribe(db, actor, event_types=["invoice.issued"])
    make_hire(db, actor)
    assert sync_webhooks(db, actor=actor)["queued"] == 0


def test_test_event_and_get_event(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    event = queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    assert event["event_type"] == "webhook.test"
    fetched = get_event(db, int(event["id"]))
    assert fetched["attempts_detail"] == []
    assert fetched["subscription_name"] == "ops"
    assert list_events(db, status="queued")[0]["id"] == event["id"]
    assert list_events(db, status="dead") == []
