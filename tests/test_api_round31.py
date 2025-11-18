"""API methods for approvals, data quality and rostering."""

from __future__ import annotations

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.catalogue import create_customer
from standfast.store import Database

NAMES = (
    "approval.create",
    "approval.list",
    "approval.get",
    "approval.decide",
    "approval.apply",
    "approval.cancel",
    "approval.expire",
    "approval.delegate",
    "approval.delegations",
    "approval.revoke_delegation",
    "approval.summary",
    "approval.queue",
    "approval.ageing",
    "data_quality.rule_create",
    "data_quality.install_standard",
    "data_quality.rules",
    "data_quality.rule_enable",
    "data_quality.run",
    "data_quality.runs",
    "data_quality.get_run",
    "data_quality.summary",
    "data_quality.trend",
    "data_quality.persistent",
    "roster.pattern_create",
    "roster.patterns",
    "roster.pattern_retire",
    "roster.period_create",
    "roster.periods",
    "roster.get",
    "roster.assign",
    "roster.unassign",
    "roster.rotation",
    "roster.validate",
    "roster.conflicts",
    "roster.fairness",
    "roster.publish",
    "roster.archive",
)


def test_round31_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in NAMES:
        assert name in methods, name
    assert methods["approval.create"]["mutating"] is True
    assert methods["approval.list"]["mutating"] is False
    assert methods["data_quality.run"]["mutating"] is True
    assert methods["roster.fairness"]["mutating"] is False


def test_approval_and_data_quality_via_api(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    status, envelope = rpc(
        db,
        "approval.create",
        {
            "subject_kind": "credit_limit",
            "subject_id": int(customer["id"]),
            "title": "Raise limit",
            "steps": ["role:manager"],
            "requested_on": "2026-12-27",
            "expires_on": "2027-01-10",
            "amount_cents": 500_000,
        },
        actor=actor,
    )
    assert status == 200, envelope
    chain_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "approval.decide",
        {
            "id": chain_id,
            "decision": "approve",
            "decided_on": "2026-12-28",
            "as_role": "manager",
        },
        actor="jo",
    )
    assert status == 200, envelope
    assert envelope["result"]["status"] == "approved"
    status, envelope = rpc(db, "data_quality.install_standard", {}, actor=actor)
    assert status == 200, envelope
    status, envelope = rpc(db, "data_quality.run", {"run_on": "2026-12-28"}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["rules_evaluated"] == 9
    status, envelope = rpc(
        db,
        "roster.period_create",
        {
            "name": "Week 1",
            "starts_on": "2027-01-04",
            "ends_on": "2027-01-10",
        },
        actor=actor,
    )
    assert status == 200, envelope
    assert envelope["result"]["status"] == "draft"


def test_approval_create_rejects_bad_steps_param(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    base = {
        "subject_kind": "credit_limit",
        "subject_id": int(customer["id"]),
        "title": "Raise limit",
        "requested_on": "2026-12-27",
        "expires_on": "2027-01-10",
        "amount_cents": 500_000,
    }
    for steps in ("role:manager", [1], ["  "], []):
        status, envelope = rpc(db, "approval.create", {**base, "steps": steps}, actor=actor)
        assert status != 200, (steps, envelope)
