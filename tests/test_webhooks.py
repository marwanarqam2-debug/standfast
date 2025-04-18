"""Webhook subscription validation and lifecycle."""

from __future__ import annotations

import pytest

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.settings import set_setting
from standfast.store import Database
from standfast.webhooks import (
    create_subscription,
    get_subscription,
    list_subscriptions,
    set_subscription_status,
    update_subscription,
)


def subscribe(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "name": "ops",
        "url": "https://example.invalid/hook",
        "event_types": ["hire.created", "invoice.issued"],
        "secret_ref": "STANDFAST_HOOK_SECRET",
    }
    kwargs.update(overrides)
    return create_subscription(db, **kwargs)


def test_create_and_read_back(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    assert row["status"] == "active"
    assert row["event_types"] == ["hire.created", "invoice.issued"]
    assert row["max_attempts"] == 5
    assert "event_types_json" not in row
    assert get_subscription(db, int(row["id"]))["name"] == "ops"
    listed = list_subscriptions(db)
    assert listed[0]["queued_events"] == 0 and listed[0]["dead_events"] == 0


def test_duplicate_name_refused(db: Database, actor: str) -> None:
    subscribe(db, actor)
    with pytest.raises(ConflictError) as exc:
        subscribe(db, actor)
    assert exc.value.code == "webhook_subscription_exists"


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.invalid/hook",
        "https://",
        "not a url",
        "https://user:pass@example.invalid/hook",
        "https://example.invalid/hook#frag",
    ],
)
def test_bad_urls_refused(db: Database, actor: str, url: str) -> None:
    with pytest.raises(ValidationError):
        subscribe(db, actor, url=url)


@pytest.mark.parametrize("ref", ["lower_case", "has space", "AB", "1ABC", "s3cr3t-value"])
def test_secret_ref_must_be_env_name(db: Database, actor: str, ref: str) -> None:
    with pytest.raises(ValidationError) as exc:
        subscribe(db, actor, secret_ref=ref)
    assert exc.value.code == "webhook_secret_ref_invalid"


def test_event_types_closed_list(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as exc:
        subscribe(db, actor, event_types=["hire.exploded"])
    assert exc.value.code == "webhook_event_type_unknown"
    with pytest.raises(ValidationError):
        subscribe(db, actor, event_types=[])
    row = subscribe(db, actor, event_types=["hire.created", "hire.created"])
    assert row["event_types"] == ["hire.created"]


def test_max_attempts_bounded(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        subscribe(db, actor, max_attempts=0)
    with pytest.raises(ValidationError):
        subscribe(db, actor, max_attempts=11)


def test_pause_resume_and_unchanged(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    paused = set_subscription_status(
        db, actor=actor, subscription_id=int(row["id"]), status="paused"
    )
    assert paused["status"] == "paused"
    with pytest.raises(ConflictError):
        set_subscription_status(db, actor=actor, subscription_id=int(row["id"]), status="paused")
    resumed = set_subscription_status(
        db, actor=actor, subscription_id=int(row["id"]), status="active"
    )
    assert resumed["status"] == "active"
    assert list_subscriptions(db, status="paused") == []


def test_update_subscription(db: Database, actor: str) -> None:
    row = subscribe(db, actor)
    updated = update_subscription(
        db,
        actor=actor,
        subscription_id=int(row["id"]),
        url="http://127.0.0.1:9000/hook",
        event_types=["quote.accepted"],
        max_attempts=3,
    )
    assert updated["url"] == "http://127.0.0.1:9000/hook"
    assert updated["event_types"] == ["quote.accepted"]
    assert updated["max_attempts"] == 3
    with pytest.raises(ValidationError):
        update_subscription(db, actor=actor, subscription_id=int(row["id"]))


def test_missing_subscription(db: Database) -> None:
    with pytest.raises(NotFoundError) as exc:
        get_subscription(db, 999)
    assert exc.value.code == "webhook_subscription_not_found"


def test_default_max_attempts_from_setting(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="webhooks.default_max_attempts", value=3)
    row = subscribe(db, actor)
    assert row["max_attempts"] == 3
    explicit = subscribe(db, actor, name="other", max_attempts=7)
    assert explicit["max_attempts"] == 7


def test_round27_event_types_subscribable(db: Database, actor: str) -> None:
    from standfast.webhooks import EVENT_TYPES, SUBSCRIBABLE_EVENT_TYPES

    assert EVENT_TYPES["disposal.award"] == "disposal_lot.awarded"
    assert "weather.recorded" in SUBSCRIBABLE_EVENT_TYPES
    row = subscribe(db, actor, event_types=["disposal_lot.settled"])
    assert row["event_types"] == ["disposal_lot.settled"]
