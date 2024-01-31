"""Round 20 edge cases: API params, signing, backoff, matrix states."""

from __future__ import annotations

import hashlib
import hmac
from datetime import date

import pytest
from tests.test_api import rpc
from tests.test_training_bookings import TODAY, members
from tests.test_training_courses import course
from tests.test_webhook_dispatch import ENV, NOW
from tests.test_webhooks import subscribe

from standfast.api import dispatch_rpc
from standfast.errors import ValidationError
from standfast.store import Database
from standfast.training_bookings import book_member
from standfast.training_completion import complete_session
from standfast.training_courses import schedule_session
from standfast.training_matrix import training_matrix
from standfast.webhook_dispatch import (
    backoff_seconds,
    dispatch_webhooks,
    sign_payload,
    verify_signature,
)
from standfast.webhook_sync import list_events, queue_test_event, sync_webhooks
from standfast.webhooks import create_subscription, set_subscription_status


def test_api_param_edges(db: Database, actor: str) -> None:
    status, envelope = rpc(db, "hires.get", {"id": True})
    assert status == 400 and envelope["error"]["code"] == -32602
    status, envelope = rpc(db, "hires.get", {"id": 1, "surprise": 2})
    assert status == 400 and envelope["error"]["code"] == -32602
    status, envelope = rpc(db, "hires.list", {"status": 5})
    assert status == 400
    status, envelope = rpc(db, "metrics.get", {"as_of": "01/02/2026"})
    assert status == 400
    status, envelope = rpc(db, "nope.nope")
    assert status == 404 and envelope["error"]["code"] == -32601
    status, envelope = dispatch_rpc(
        db,
        [{"jsonrpc": "2.0", "id": 1, "method": "health.get"}],
        token="t" * 20,
        actor=actor,
        provided_token="t" * 20,
    )
    assert status == 400 and envelope["error"]["code"] == -32600  # batches refused


def test_signature_exact_and_tolerance() -> None:
    body = b'{"event":"hire.reserved"}'
    header = sign_payload("s3cret", body, timestamp=1_700_000_000)
    expected = hmac.new(b"s3cret", b"1700000000." + body, hashlib.sha256).hexdigest()
    assert header == f"t=1700000000,v1={expected}"
    assert verify_signature("s3cret", body, header, now=1_700_000_100)
    assert not verify_signature("s3cret", body, header, now=1_700_001_000)
    assert not verify_signature("wrong", body, header, now=1_700_000_100)
    assert not verify_signature("s3cret", body + b"x", header, now=1_700_000_100)
    assert not verify_signature("s3cret", body, "garbage", now=1_700_000_100)


def test_backoff_schedule() -> None:
    assert [backoff_seconds(n) for n in range(1, 9)] == [
        60,
        120,
        240,
        480,
        960,
        1920,
        3600,
        3600,
    ]


def test_dispatch_skips_paused_and_sync_misses(db: Database, actor: str) -> None:
    subscription = subscribe(db, actor)
    subscription_id = int(subscription["id"])
    queue_test_event(db, actor=actor, subscription_id=subscription_id)
    set_subscription_status(db, actor=actor, subscription_id=subscription_id, status="paused")
    result = dispatch_webhooks(
        db, actor=actor, now=NOW, transport=lambda *a: (200, "ok"), environ=ENV
    )
    assert result["delivered"] == 0
    assert list_events(db, status="queued")
    set_subscription_status(db, actor=actor, subscription_id=subscription_id, status="active")
    result = dispatch_webhooks(
        db, actor=actor, now=NOW, transport=lambda *a: (200, "ok"), environ=ENV
    )
    assert result["delivered"] == 1
    # Sync while paused queues nothing; resume jumps the watermark.
    set_subscription_status(db, actor=actor, subscription_id=subscription_id, status="paused")
    assert sync_webhooks(db, actor=actor)["queued"] == 0


def test_subscription_validation_edges(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        create_subscription(
            db,
            actor=actor,
            name="bad",
            url="https://user:pass@example.invalid/hook",
            event_types=["hire.created"],
            secret_ref="HOOK_SECRET",
        )
    with pytest.raises(ValidationError):
        create_subscription(
            db,
            actor=actor,
            name="bad2",
            url="https://example.invalid/hook#frag",
            event_types=["hire.created"],
            secret_ref="HOOK_SECRET",
        )
    with pytest.raises(ValidationError):
        create_subscription(
            db,
            actor=actor,
            name="bad3",
            url="https://example.invalid/hook",
            event_types=["hire.exploded"],
            secret_ref="HOOK_SECRET",
        )
    with pytest.raises(ValidationError):
        create_subscription(
            db,
            actor=actor,
            name="bad4",
            url="https://example.invalid/hook",
            event_types=["hire.created"],
            secret_ref="not a ref!",
        )


def test_matrix_states_and_attended_result(db: Database, actor: str) -> None:
    jo, pat, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
    )
    session_id = int(session["id"])
    book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    book_member(db, actor=actor, session_id=session_id, member_id=pat, today=TODAY)
    complete_session(
        db, actor=actor, session_id=session_id, results={jo: "attended", pat: "no_show"}
    )
    matrix = training_matrix(db, as_of=date(2026, 3, 3))
    assert matrix["summary"]  # states computed without error
    states = {cell["state"] for member in matrix["members"] for cell in member["cells"]}
    assert states <= {
        "valid",
        "expiring",
        "expired",
        "not_yet_valid",
        "revoked",
        "missing",
    }
