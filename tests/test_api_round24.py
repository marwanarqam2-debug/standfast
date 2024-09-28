"""API methods for simulation and audit analytics."""

from __future__ import annotations

from tests.test_api import rpc

from standfast.simulation import create_scenario
from standfast.store import Database


def test_simulation_and_audit_methods(db: Database, actor: str) -> None:
    scenario = create_scenario(db, actor=actor, name="Rise", price_change_bp=1000)
    status, envelope = rpc(db, "simulation.list")
    assert status == 200
    assert envelope["result"][0]["name"] == "Rise"
    status, envelope = rpc(db, "simulation.get", {"id": scenario["id"]})
    assert status == 200 and envelope["result"]["reference"] == "SCN-000001"
    status, envelope = rpc(db, "simulation.run", {"id": scenario["id"], "as_of": "2026-03-02"})
    assert status == 200
    assert envelope["result"]["label"] == "projection"
    run_id = envelope["result"]["run_id"]
    status, envelope = rpc(db, "simulation.runs", {"scenario_id": scenario["id"]})
    assert status == 200 and len(envelope["result"]) == 1
    status, envelope = rpc(db, "simulation.compare", {"run_id": run_id, "other_run_id": run_id})
    assert status == 200
    assert envelope["result"]["deltas"]["net_benefit_cents"] == 0
    status, envelope = rpc(db, "audit.summary", {"as_of": "2026-03-02"})
    assert status == 200 and envelope["result"]["segregation_findings"] == 0
    status, envelope = rpc(db, "audit.actors")
    assert status == 200 and envelope["result"]
    status, envelope = rpc(db, "audit.segregation")
    assert status == 200 and envelope["result"] == []
    status, envelope = rpc(db, "audit.dormant", {"as_of": "2026-03-02", "days": 30})
    assert status == 200 and envelope["result"]["dormant_days"] == 30
    status, envelope = rpc(db, "simulation.run", {"id": scenario["id"]})
    assert status == 400  # as_of is required, never silently defaulted
