"""Insurance claims: cover window, excess arithmetic, lifecycle."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import StateError, ValidationError
from standfast.insurance import cancel_policy, create_policy
from standfast.insurance_claims import (
    assess_claim,
    close_claim,
    list_claims,
    notify_claim,
    reject_claim,
    settle_claim,
)
from standfast.store import Database


def _policy(db: Database, actor: str) -> dict:
    return create_policy(
        db,
        actor=actor,
        kind="plant",
        insurer="Acme Mutual",
        policy_number="PN-1",
        cover_limit_cents=1_000_000,
        excess_cents=50_000,
        premium_cents=120_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )


def _claim(db: Database, actor: str, policy_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "policy_id": policy_id,
        "occurred_on": date(2026, 3, 1),
        "notified_on": date(2026, 3, 4),
        "description": "tubes crushed by telehandler",
        "amount_claimed_cents": 400_000,
    }
    kwargs.update(overrides)
    return notify_claim(db, **kwargs)


def test_notify_and_settle_with_default_excess(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    claim = _claim(db, actor, policy["id"])
    assert claim["reference"] == "CLM-000001"
    assert claim["status"] == "notified"
    assessed = assess_claim(db, actor=actor, claim_id=claim["id"])
    assert assessed["status"] == "assessed"
    settled = settle_claim(
        db,
        actor=actor,
        claim_id=claim["id"],
        settled_on=date(2026, 4, 1),
        amount_settled_cents=350_000,
    )
    assert settled["excess_applied_cents"] == 50_000
    assert settled["net_recovery_cents"] == 350_000
    closed = close_claim(db, actor=actor, claim_id=claim["id"], closed_on=date(2026, 4, 2))
    assert closed["status"] == "closed"


def test_settlement_capped_by_claim_limit_and_excess(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    claim = _claim(db, actor, policy["id"])
    with pytest.raises(ValidationError):
        settle_claim(
            db,
            actor=actor,
            claim_id=claim["id"],
            settled_on=date(2026, 4, 1),
            amount_settled_cents=350_001,
        )
    big = _claim(db, actor, policy["id"], amount_claimed_cents=2_000_000)
    with pytest.raises(ValidationError):
        # Limit 1,000,000 less excess 50,000 caps payment at 950,000.
        settle_claim(
            db,
            actor=actor,
            claim_id=big["id"],
            settled_on=date(2026, 4, 1),
            amount_settled_cents=950_001,
        )
    settled = settle_claim(
        db,
        actor=actor,
        claim_id=big["id"],
        settled_on=date(2026, 4, 1),
        amount_settled_cents=950_000,
    )
    assert settled["status"] == "settled"


def test_small_loss_is_all_excess(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    claim = _claim(db, actor, policy["id"], amount_claimed_cents=30_000)
    settled = settle_claim(
        db,
        actor=actor,
        claim_id=claim["id"],
        settled_on=date(2026, 4, 1),
        amount_settled_cents=0,
    )
    assert settled["excess_applied_cents"] == 30_000


def test_claim_outside_cover_refused(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    with pytest.raises(ValidationError):
        _claim(db, actor, policy["id"], occurred_on=date(2027, 1, 1), notified_on=date(2027, 1, 2))
    with pytest.raises(ValidationError):
        _claim(db, actor, policy["id"], notified_on=date(2026, 2, 1))


def test_reject_and_state_guards(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    claim = _claim(db, actor, policy["id"])
    with pytest.raises(StateError):
        close_claim(db, actor=actor, claim_id=claim["id"], closed_on=date(2026, 4, 1))
    rejected = reject_claim(db, actor=actor, claim_id=claim["id"], reason="wear and tear")
    assert rejected["status"] == "rejected"
    with pytest.raises(StateError):
        settle_claim(
            db,
            actor=actor,
            claim_id=claim["id"],
            settled_on=date(2026, 4, 1),
            amount_settled_cents=1,
        )
    assert [row["id"] for row in list_claims(db, status="rejected")] == [claim["id"]]


def test_cancel_blocked_by_open_claim(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    _claim(db, actor, policy["id"])
    with pytest.raises(StateError):
        cancel_policy(db, actor=actor, policy_id=policy["id"], reason="switched")
