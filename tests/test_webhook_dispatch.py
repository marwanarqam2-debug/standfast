"""Webhook dispatch: signing, backoff, dead-letter, retry."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest
from tests.test_webhooks import subscribe

from standfast.errors import ConflictError, ValidationError
from standfast.store import Database
from standfast.webhook_dispatch import (
    backoff_seconds,
    cancel_event,
    dispatch_webhooks,
    retry_event,
    sign_payload,
    verify_signature,
)
from standfast.webhook_sync import get_event, queue_test_event

NOW = datetime(2027, 2, 1, 12, 0, tzinfo=timezone.utc)
ENV = {"STANDFAST_HOOK_SECRET": "test-secret"}


def queued(db: Database, actor: str, **overrides: object) -> int:
    row = subscribe(db, actor, **overrides)
    event = queue_test_event(db, actor=actor, subscription_id=int(row["id"]))
    return int(event["id"])


def test_signature_exact_hmac() -> None:
    body = b'{"event":"webhook.test"}'
    header = sign_payload("s3cret", body, timestamp=1_700_000_000)
    expected = hmac.new(b"s3cret", b"1700000000." + body, hashlib.sha256).hexdigest()
    assert header == f"t=1700000000,v1={expected}"
    assert verify_signature("s3cret", body, header, now=1_700_000_100)
    assert not verify_signature("wrong", body, header, now=1_700_000_100)
    assert not verify_signature("s3cret", body + b"x", header, now=1_700_000_100)
    assert not verify_signature("s3cret", body, header, now=1_700_001_000)
    assert not verify_signature("s3cret", body, "garbage", now=1_700_000_100)


def test_backoff_schedule() -> None:
    assert [backoff_seconds(n) for n in range(1, 8)] == [60, 120, 240, 480, 960, 1920, 3600]
    with pytest.raises(ValidationError):
        backoff_seconds(0)


def test_dispatch_delivers_signed_payload(db: Database, actor: str) -> None:
    event_id = queued(db, actor)
    seen: dict = {}

    def transport(url: str, body: bytes, headers: object, timeout: float) -> tuple[int, str]:
        seen.update(url=url, body=body, headers=dict(headers))  # type: ignore[arg-type]
        return 204, ""

    report = dispatch_webhooks(db, actor=actor, now=NOW, transport=transport, environ=ENV)
    assert report["delivered"] == 1 and report["failed"] == 0
    assert seen["url"] == "https://example.invalid/hook"
    assert json.loads(seen["body"])["event"] == "webhook.test"
    assert seen["headers"]["X-Standfast-Delivery"] == str(event_id)
    assert verify_signature(
        "test-secret",
        seen["body"],
        seen["headers"]["X-Standfast-Signature"],
        now=int(NOW.timestamp()),
    )
    event = get_event(db, event_id)
    assert event["status"] == "delivered" and event["delivered_at"] is not None
    assert event["attempts_detail"][0]["http_status"] == 204


def test_dispatch_missing_secret_sends_nothing(db: Database, actor: str) -> None:
    event_id = queued(db, actor)
    calls: list = []
    with pytest.raises(ValidationError) as exc:
        dispatch_webhooks(
            db,
            actor=actor,
            now=NOW,
            transport=lambda *a: calls.append(a) or (200, ""),
            environ={},
        )
    assert exc.value.code == "webhook_secret_missing"
    assert "STANDFAST_HOOK_SECRET" in exc.value.message
    assert calls == []
    assert get_event(db, event_id)["attempts"] == 0


def test_failure_backs_off_then_dead_letters(db: Database, actor: str) -> None:
    event_id = queued(db, actor, max_attempts=2)
    fail = lambda *a: (500, "boom")  # noqa: E731
    report = dispatch_webhooks(db, actor=actor, now=NOW, transport=fail, environ=ENV)
    assert report["failed"] == 1 and report["dead"] == 0
    event = get_event(db, event_id)
    assert event["status"] == "queued" and event["attempts"] == 1
    assert event["next_attempt_at"] == (NOW + timedelta(seconds=60)).isoformat(timespec="seconds")
    # Not due yet: a second dispatch at the same moment does nothing.
    assert (
        dispatch_webhooks(db, actor=actor, now=NOW, transport=fail, environ=ENV)["attempted"] == 0
    )
    later = NOW + timedelta(seconds=61)
    report = dispatch_webhooks(db, actor=actor, now=later, transport=fail, environ=ENV)
    assert report["dead"] == 1
    event = get_event(db, event_id)
    assert event["status"] == "dead" and "HTTP 500" in str(event["last_error"])
    assert [a["attempt_number"] for a in event["attempts_detail"]] == [1, 2]


def test_retry_dead_event_keeps_history(db: Database, actor: str) -> None:
    event_id = queued(db, actor, max_attempts=1)
    dispatch_webhooks(db, actor=actor, now=NOW, transport=lambda *a: (503, ""), environ=ENV)
    assert get_event(db, event_id)["status"] == "dead"
    retried = retry_event(db, actor=actor, event_id=event_id)
    assert retried["status"] == "queued" and retried["attempts"] == 0
    with pytest.raises(ConflictError):
        retry_event(db, actor=actor, event_id=event_id)
    dispatch_webhooks(
        db,
        actor=actor,
        now=NOW + timedelta(days=1),
        transport=lambda *a: (200, "ok"),
        environ=ENV,
    )
    event = get_event(db, event_id)
    assert event["status"] == "delivered"
    assert [a["attempt_number"] for a in event["attempts_detail"]] == [1, 2]


def test_cancel_queued_event(db: Database, actor: str) -> None:
    event_id = queued(db, actor)
    cancelled = cancel_event(db, actor=actor, event_id=event_id, reason="receiver retired")
    assert cancelled["status"] == "cancelled"
    assert dispatch_webhooks(db, actor=actor, now=NOW, environ=ENV)["attempted"] == 0
    with pytest.raises(ConflictError):
        cancel_event(db, actor=actor, event_id=event_id, reason="again")


def test_transport_error_recorded(db: Database, actor: str) -> None:
    event_id = queued(db, actor)

    def explode(*args: object) -> tuple[int, str]:
        raise TimeoutError("timed out")

    report = dispatch_webhooks(db, actor=actor, now=NOW, transport=explode, environ=ENV)
    assert report["failed"] == 1
    event = get_event(db, event_id)
    assert "timed out" in str(event["last_error"])
    assert event["attempts_detail"][0]["http_status"] is None
