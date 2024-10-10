"""Export includes simulation scenarios, purchases and runs (107)."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component
from standfast.data_export import export_json
from standfast.simulation import add_purchase, create_scenario, run_scenario
from standfast.store import Database


def test_export_includes_simulation(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    scenario = create_scenario(db, actor=actor, name="Rise", price_change_bp=500)
    add_purchase(
        db,
        actor=actor,
        scenario_id=int(scenario["id"]),
        sku="TUBE-1",
        quantity=2,
        unit_cost_cents=2000,
    )
    run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=date(2026, 3, 2))
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 107
    assert envelope["counts"]["simulation_scenarios"] == 1
    assert envelope["counts"]["simulation_purchases"] == 1
    assert envelope["counts"]["simulation_runs"] == 1
    exported = envelope["entities"]["simulation_scenarios"][0]
    assert exported["purchases"][0]["quantity"] == 2


def test_export_includes_audit_trail(db: Database, actor: str) -> None:
    create_scenario(db, actor=actor, name="Audited")
    envelope = export_json(db, actor=actor)
    actions = [row["action"] for row in envelope["entities"]["audit_log"]]
    assert "simulation.scenario_create" in actions
    assert envelope["counts"]["audit_log"] == len(actions)
