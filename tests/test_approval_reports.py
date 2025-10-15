"""Approval summary, queues and ageing."""

from __future__ import annotations

from datetime import date

from standfast.approval_reports import (
    approval_ageing,
    approval_summary,
    pending_by_approver,
)
from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_customer
from standfast.store import Database

REQ = date(2026, 12, 27)


def _chain(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": actor,
        "subject_kind": "credit_limit",
        "subject_id": customer_id,
        "title": "Raise",
        "steps": ["role:manager"],
        "requested_on": REQ,
        "expires_on": date(2027, 1, 10),
        "amount_cents": 500_000,
    }
    values.update(overrides)
    return create_chain(db, **values)  # type: ignore[arg-type]


def test_summary_rates_and_queues(db: Database, actor: str) -> None:
    empty = approval_summary(db, as_of=REQ)
    assert empty["total"] == 0
    assert empty["approval_rate_bp"] is None

    acme = int(create_customer(db, actor=actor, name="Acme")["id"])
    beta = int(create_customer(db, actor=actor, name="Beta")["id"])
    chain = _chain(db, actor, acme)
    decide_step(
        db,
        actor="pat",
        chain_id=int(chain["id"]),
        decision="approve",
        decided_on=REQ,
        as_role="manager",
    )
    _chain(db, actor, beta, steps=["named:jo"], expires_on=date(2026, 12, 29))
    summary = approval_summary(db, as_of=REQ)
    assert summary["total"] == 2
    assert summary["approved"] == 1
    assert summary["pending"] == 1
    assert summary["approval_rate_bp"] == 10_000
    assert summary["approved_unapplied"] == 1
    queue = pending_by_approver(db, as_of=REQ)
    assert queue == [
        {
            "approver": "jo",
            "pending_chains": 1,
            "past_expiry": 0,
            "earliest_expiry": "2026-12-29",
        }
    ]


def test_ageing_buckets(db: Database, actor: str) -> None:
    acme = int(create_customer(db, actor=actor, name="Acme")["id"])
    beta = int(create_customer(db, actor=actor, name="Beta")["id"])
    gamma = int(create_customer(db, actor=actor, name="Gamma")["id"])
    _chain(db, actor, acme, requested_on=date(2026, 12, 20), expires_on=date(2026, 12, 26))
    _chain(db, actor, beta, expires_on=date(2026, 12, 29))
    _chain(db, actor, gamma, expires_on=date(2027, 1, 20))
    ageing = approval_ageing(db, as_of=REQ)
    assert ageing["pending"] == 3
    assert ageing["buckets"] == {
        "past_expiry": 1,
        "due_0_2_days": 1,
        "due_3_7_days": 0,
        "due_over_7_days": 1,
    }
    assert ageing["chains"][0]["days_to_expiry"] == -1
