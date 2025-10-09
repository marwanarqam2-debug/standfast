"""API methods for investigations and hire profitability."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.incidents import record_incident
from standfast.store import Database


def test_round30_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in (
        "investigation.open",
        "investigation.evidence",
        "investigation.conclude",
        "investigation.sign_off",
        "investigation.root_causes",
        "profitability.hire",
        "profitability.distribution",
        "profitability.loss_making",
        "profitability.customers",
    ):
        assert name in methods
    assert methods["investigation.open"]["mutating"] is True
    assert methods["investigation.list"]["mutating"] is False
    assert methods["profitability.hire"]["mutating"] is False


def test_investigation_via_api(db: Database, actor: str) -> None:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 20),
        severity="moderate",
        description="Board slipped",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, 20),
    )
    status, envelope = rpc(
        db,
        "investigation.open",
        {
            "incident_id": int(incident["id"]),
            "title": "Board slip investigation",
            "lead_investigator": "lee",
            "opened_on": "2026-12-21",
            "due_on": "2027-01-04",
        },
        actor=actor,
    )
    assert status == 200, envelope
    investigation_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "investigation.evidence",
        {
            "id": investigation_id,
            "kind": "photo",
            "description": "Toe boards missing",
            "collected_by": "lee",
            "collected_on": "2026-12-21",
        },
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "investigation.get", {"id": investigation_id}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["evidence_count"] == 1
    status, envelope = rpc(db, "investigation.summary", {"as_of": "2027-01-10"}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["overdue"] == 1
    status, envelope = rpc(db, "profitability.distribution", {}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["hire_count"] == 0
