"""Approval chains: creation, segregated decisions, expiry."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.approvals import (
    cancel_chain,
    create_chain,
    decide_step,
    expire_chains,
    get_chain,
    list_chains,
    parse_step_spec,
)
from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database

REQ = date(2026, 12, 27)
EXP = date(2027, 1, 10)


def _customer(db: Database, actor: str) -> int:
    row = create_customer(db, actor=actor, name="Acme", credit_limit_cents=100_000)
    return int(row["id"])


def _chain(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": actor,
        "subject_kind": "credit_limit",
        "subject_id": customer_id,
        "title": "Raise credit limit",
        "steps": ["role:manager", "named:jo"],
        "requested_on": REQ,
        "expires_on": EXP,
        "amount_cents": 500_000,
    }
    values.update(overrides)
    return create_chain(db, **values)  # type: ignore[arg-type]


def test_create_chain_snapshots_subject(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    chain = _chain(db, actor, customer_id)
    assert chain["reference"] == "APR-000001"
    assert chain["subject_reference"] == "Acme"
    assert chain["amount_cents"] == 500_000
    assert chain["status"] == "pending"
    assert chain["current_step"] == 1
    assert [s["required_role"] for s in chain["steps"]] == ["manager", None]
    assert chain["steps"][1]["named_approver"] == "jo"
    # a second pending chain for the same subject is refused
    with pytest.raises(ConflictError) as exc:
        _chain(db, actor, customer_id)
    assert exc.value.code == "approval_chain_already_pending"


def test_create_chain_validation(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, steps=[])
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, steps=["role:manager"] * 9)
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, steps=["boss"])
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, amount_cents=None)
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, amount_bp=500)
    with pytest.raises(ValidationError):
        _chain(db, actor, customer_id, expires_on=date(2026, 12, 1))
    assert parse_step_spec(" named: jo ") == (None, "jo")


def test_decide_in_order_with_segregation(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    chain = _chain(db, actor, customer_id)
    chain_id = int(chain["id"])
    # the requester never decides, even stating the right role
    with pytest.raises(ConflictError) as exc:
        decide_step(
            db,
            actor=actor,
            chain_id=chain_id,
            decision="approve",
            decided_on=REQ,
            as_role="manager",
        )
    assert exc.value.code == "approval_segregation"
    # a role step needs the stated role
    with pytest.raises(ConflictError) as exc:
        decide_step(
            db,
            actor="pat",
            chain_id=chain_id,
            decision="approve",
            decided_on=REQ,
            as_role="finance",
        )
    assert exc.value.code == "approval_role_required"
    decided = decide_step(
        db,
        actor="pat",
        chain_id=chain_id,
        decision="approve",
        decided_on=REQ,
        as_role="manager",
    )
    assert decided["status"] == "pending"
    assert decided["current_step"] == 2
    assert decided["approved_step_count"] == 1
    # pat cannot also decide step two; only jo (named) can
    with pytest.raises(ConflictError):
        decide_step(db, actor="pat", chain_id=chain_id, decision="approve", decided_on=REQ)
    with pytest.raises(ConflictError) as exc:
        decide_step(db, actor="kim", chain_id=chain_id, decision="approve", decided_on=REQ)
    assert exc.value.code == "approval_not_named_approver"
    decided = decide_step(db, actor="jo", chain_id=chain_id, decision="approve", decided_on=REQ)
    assert decided["status"] == "approved"
    assert decided["decided_on"] == REQ.isoformat()
    assert decided["current_step"] is None
    with pytest.raises(StateError):
        decide_step(db, actor="jo", chain_id=chain_id, decision="approve", decided_on=REQ)


def test_reject_ends_chain(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    chain = _chain(db, actor, customer_id, steps=["role:finance"])
    decided = decide_step(
        db,
        actor="pat",
        chain_id=int(chain["id"]),
        decision="reject",
        decided_on=REQ,
        as_role="finance",
        notes="too much",
    )
    assert decided["status"] == "rejected"
    assert decided["steps"][0]["decision_notes"] == "too much"


def test_expiry_blocks_decision_and_sweeps(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    chain = _chain(db, actor, customer_id, steps=["role:manager"])
    chain_id = int(chain["id"])
    with pytest.raises(StateError) as exc:
        decide_step(
            db,
            actor="pat",
            chain_id=chain_id,
            decision="approve",
            decided_on=date(2027, 1, 11),
            as_role="manager",
        )
    assert exc.value.code == "approval_chain_expired"
    listed = list_chains(db, as_of=date(2027, 1, 11))
    assert listed[0]["is_expired"] is True
    assert listed[0]["days_to_expiry"] == -1
    result = expire_chains(db, actor=actor, as_of=date(2027, 1, 11))
    assert result["expired_count"] == 1
    assert get_chain(db, chain_id)["status"] == "expired"
    # expiry frees the subject for a fresh chain
    again = _chain(db, actor, customer_id, steps=["role:manager"])
    assert again["status"] == "pending"


def test_cancel_only_by_requester(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    chain = _chain(db, actor, customer_id, steps=["role:manager"])
    chain_id = int(chain["id"])
    with pytest.raises(ConflictError) as exc:
        cancel_chain(db, actor="pat", chain_id=chain_id, reason="no", cancelled_on=REQ)
    assert exc.value.code == "approval_cancel_not_requester"
    cancelled = cancel_chain(
        db, actor=actor, chain_id=chain_id, reason="changed mind", cancelled_on=REQ
    )
    assert cancelled["status"] == "cancelled"
