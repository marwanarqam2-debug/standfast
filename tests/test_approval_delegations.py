"""Delegations: windows, scope, overlap, revocation, use in chains."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.approval_delegations import (
    create_delegation,
    list_delegations,
    revoke_delegation,
)
from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_customer
from standfast.errors import ConflictError
from standfast.store import Database

START = date(2026, 12, 27)
END = date(2027, 1, 3)


def _delegation(db: Database, actor: str, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": actor,
        "delegator": "jo",
        "delegate": "kim",
        "starts_on": START,
        "ends_on": END,
        "reason": "annual leave",
    }
    values.update(overrides)
    return create_delegation(db, **values)  # type: ignore[arg-type]


def test_delegation_window_and_overlap(db: Database, actor: str) -> None:
    row = _delegation(db, actor)
    assert row["subject_kind"] is None
    listed = list_delegations(db, delegate="kim", as_of=date(2026, 12, 30))
    assert listed[0]["is_active"] is True
    listed = list_delegations(db, delegate="kim", as_of=date(2027, 1, 4))
    assert listed[0]["is_active"] is False
    # overlapping delegation from the same delegator is refused
    with pytest.raises(ConflictError) as exc:
        _delegation(db, actor, delegate="pat")
    assert exc.value.code == "delegation_overlap"
    # a scoped delegation still overlaps an unscoped one
    with pytest.raises(ConflictError):
        _delegation(db, actor, delegate="pat", subject_kind="credit_limit")
    with pytest.raises(ConflictError):
        _delegation(db, actor, delegator="kim", delegate="kim")


def test_delegate_decides_named_step(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    chain = create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise limit",
        steps=["named:jo"],
        requested_on=START,
        expires_on=date(2027, 1, 10),
        amount_cents=500_000,
    )
    # before the delegation exists kim cannot decide
    with pytest.raises(ConflictError):
        decide_step(
            db,
            actor="kim",
            chain_id=int(chain["id"]),
            decision="approve",
            decided_on=date(2026, 12, 30),
        )
    _delegation(db, actor, subject_kind="credit_limit")
    decided = decide_step(
        db,
        actor="kim",
        chain_id=int(chain["id"]),
        decision="approve",
        decided_on=date(2026, 12, 30),
    )
    assert decided["status"] == "approved"
    assert decided["steps"][0]["decided_by"] == "kim"
    assert decided["steps"][0]["delegated_from"] == "jo"


def test_scoped_delegation_does_not_cover_other_kinds(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    chain = create_chain(
        db,
        actor=actor,
        subject_kind="price_discount",
        subject_id=int(customer["id"]),
        title="Discount",
        steps=["named:jo"],
        requested_on=START,
        expires_on=date(2027, 1, 10),
        amount_bp=750,
    )
    _delegation(db, actor, subject_kind="credit_limit")
    with pytest.raises(ConflictError) as exc:
        decide_step(
            db,
            actor="kim",
            chain_id=int(chain["id"]),
            decision="approve",
            decided_on=date(2026, 12, 30),
        )
    assert exc.value.code == "approval_not_named_approver"


def test_revoke_delegation(db: Database, actor: str) -> None:
    row = _delegation(db, actor)
    delegation_id = int(row["id"])
    with pytest.raises(ConflictError):
        revoke_delegation(
            db,
            actor="pat",
            delegation_id=delegation_id,
            reason="no",
            revoked_on=START,
        )
    revoked = revoke_delegation(
        db,
        actor="jo",
        delegation_id=delegation_id,
        reason="back early",
        revoked_on=START,
    )
    assert revoked["revoked_by"] == "jo"
    assert list_delegations(db, as_of=START)[0]["is_active"] is False
    # revocation frees the window for a new delegation
    again = _delegation(db, actor, delegate="pat")
    assert again["delegate"] == "pat"
