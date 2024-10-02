"""Metrics simulation section and audit findings."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component
from standfast.simulation import add_purchase, create_scenario, run_scenario
from standfast.store import Database

DAY = date(2026, 3, 2)


def test_simulation_metrics_section(db: Database, actor: str) -> None:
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
    scenario = create_scenario(db, actor=actor, name="Rise")
    add_purchase(
        db,
        actor=actor,
        scenario_id=int(scenario["id"]),
        sku="TUBE-1",
        quantity=3,
        unit_cost_cents=2000,
    )
    run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=DAY)
    metrics = collect_metrics(db, as_of=DAY)
    simulation = metrics["simulation"]
    assert simulation["by_status"] == {"draft": 1, "archived": 0}
    assert simulation["runs"] == 1
    assert simulation["runs_last_30_days"] == 1
    assert simulation["purchase_lines"] == 1
    assert simulation["planned_purchase_cents"] == 6000
    assert metrics["audit"]["distinct_actors"] == 1


def test_audit_metrics_findings(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-2",
        name="Tube",
        category="tube",
        stock_total=1,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    metrics = collect_metrics(db, as_of=DAY)
    assert metrics["audit"]["segregation_findings"] == 0
    assert metrics["audit"]["dormant_actors_90d"] == 0
