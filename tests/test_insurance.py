"""Insurance policies: lifecycle, derived state, renewal."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.insurance import (
    cancel_policy,
    create_policy,
    get_policy,
    list_policies,
    renew_policy,
)
from standfast.store import Database


def _policy(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "kind": "plant",
        "insurer": "Acme Mutual",
        "policy_number": "PN-1",
        "cover_limit_cents": 1_000_000,
        "excess_cents": 50_000,
        "premium_cents": 120_000,
        "valid_from": date(2026, 1, 1),
        "valid_to": date(2026, 12, 31),
    }
    kwargs.update(overrides)
    return create_policy(db, **kwargs)


def test_create_and_derived_states(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    assert policy["reference"] == "POL-000001"
    assert get_policy(db, policy["id"], as_of=date(2025, 12, 31))["state"] == "pending"
    assert get_policy(db, policy["id"], as_of=date(2026, 12, 31))["state"] == "active"
    expired = get_policy(db, policy["id"], as_of=date(2027, 1, 1))
    assert expired["state"] == "expired"
    assert expired["days_remaining"] == -1
    assert expired["claims"] == []


def test_create_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        _policy(db, actor, kind="life")
    with pytest.raises(ValidationError):
        _policy(db, actor, cover_limit_cents=0)
    with pytest.raises(ValidationError):
        _policy(db, actor, excess_cents=1_000_000)
    with pytest.raises(ValidationError):
        _policy(db, actor, valid_from=date(2026, 6, 1), valid_to=date(2026, 5, 31))


def test_overlapping_duplicate_refused(db: Database, actor: str) -> None:
    _policy(db, actor)
    with pytest.raises(ConflictError):
        _policy(db, actor, valid_from=date(2026, 6, 1), valid_to=date(2027, 5, 31))


def test_renewal_creates_new_period(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    renewed = renew_policy(
        db,
        actor=actor,
        policy_id=policy["id"],
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 12, 31),
        premium_cents=132_000,
    )
    assert renewed["id"] != policy["id"]
    assert renewed["premium_cents"] == 132_000
    assert renewed["cover_limit_cents"] == policy["cover_limit_cents"]
    assert len(list_policies(db, kind="plant", as_of=date(2027, 6, 1))) == 2
    active = list_policies(db, state="active", as_of=date(2027, 6, 1))
    assert [row["id"] for row in active] == [renewed["id"]]


def test_cancel_requires_reason_and_is_terminal(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    with pytest.raises(ValidationError):
        cancel_policy(db, actor=actor, policy_id=policy["id"], reason="  ")
    cancelled = cancel_policy(db, actor=actor, policy_id=policy["id"], reason="switched")
    assert cancelled["state"] == "cancelled"
    with pytest.raises(StateError):
        cancel_policy(db, actor=actor, policy_id=policy["id"], reason="again")
