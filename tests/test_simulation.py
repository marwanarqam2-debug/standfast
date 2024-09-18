"""What-if simulation: scenarios, purchases, exact projections."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.simulation import (
    add_purchase,
    archive_scenario,
    compare_runs,
    create_scenario,
    get_run,
    get_scenario,
    list_runs,
    list_scenarios,
    remove_purchase,
    run_scenario,
)
from standfast.store import Database

AS_OF = date(2026, 3, 2)  # a Monday


def seed(db: Database, actor: str, *, stock: int = 10, rate: int = 1000) -> None:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=100_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=stock,
        weekly_hire_rate_cents=rate,
        replacement_cost_cents=5000,
    )
    # Ten units out across the whole history window and beyond, so
    # the forecast series is a constant ten.
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=AS_OF - timedelta(weeks=10),
        expected_end_date=AS_OF + timedelta(weeks=10),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))


def test_create_list_get_and_archive(db: Database, actor: str) -> None:
    scenario = create_scenario(
        db, actor=actor, name="Price rise", price_change_bp=500, horizon_weeks=13
    )
    assert scenario["reference"] == "SCN-000001"
    assert scenario["status"] == "draft"
    with pytest.raises(ConflictError) as raised:
        create_scenario(db, actor=actor, name="Price rise")
    assert raised.value.code == "simulation_scenario_exists"
    assert [row["name"] for row in list_scenarios(db)] == ["Price rise"]
    assert list_scenarios(db, status="archived") == []
    with pytest.raises(ValidationError):
        list_scenarios(db, status="bogus")
    shown = get_scenario(db, int(scenario["id"]))
    assert shown["purchases"] == []
    assert shown["runs"] == []
    archived = archive_scenario(db, actor=actor, scenario_id=int(scenario["id"]))
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        archive_scenario(db, actor=actor, scenario_id=int(scenario["id"]))
    with pytest.raises(NotFoundError):
        get_scenario(db, 999)


def test_create_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as raised:
        create_scenario(db, actor=actor, name="x", price_change_bp=-9001)
    assert raised.value.code == "simulation_change_invalid"
    with pytest.raises(ValidationError):
        create_scenario(db, actor=actor, name="x", demand_change_bp=100_001)
    with pytest.raises(ValidationError):
        create_scenario(db, actor=actor, name="x", horizon_weeks=105)
    with pytest.raises(ValidationError):
        create_scenario(db, actor=actor, name="x", history_weeks=3)
    with pytest.raises(ValidationError):
        create_scenario(db, actor="", name="x")


def test_baseline_projection_exact(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(db, actor=actor, name="Baseline", horizon_weeks=10, history_weeks=8)
    result = run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=AS_OF)
    assert result["label"] == "projection"
    # Constant 10 units out, fleet 10, rate 1000 cents, 10 weeks.
    assert result["baseline_revenue_cents"] == 10 * 1000 * 10
    assert result["projected_revenue_cents"] == 10 * 1000 * 10
    assert result["revenue_delta_cents"] == 0
    assert result["purchase_cost_cents"] == 0
    assert result["net_benefit_cents"] == 0
    assert result["utilisation_bp"] == 10_000
    assert result["stock_out_lines"] == 0
    component = result["components"][0]
    assert component["forecast_mean_units"] == "10.0000"
    assert component["served_mean_units"] == "10.0000"
    assert any("not a booking" in text for text in result["assumptions"])


def test_price_and_demand_changes_cap_at_fleet(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(
        db,
        actor=actor,
        name="Growth",
        price_change_bp=1000,  # +10%
        demand_change_bp=5000,  # +50% demand, fleet still 10
        horizon_weeks=10,
        history_weeks=8,
    )
    result = run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=AS_OF)
    # Served stays capped at the 10-unit fleet; price lifts revenue 10%.
    assert result["projected_revenue_cents"] == 110_000
    assert result["revenue_delta_cents"] == 10_000
    assert result["stock_out_lines"] == 1
    assert result["components"][0]["shortfall_units"] == 5
    assert result["components"][0]["projected_mean_units"] == "15.0000"


def test_purchase_lifts_cap_and_costs(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(
        db,
        actor=actor,
        name="Buy tubes",
        demand_change_bp=5000,
        horizon_weeks=10,
        history_weeks=8,
    )
    line = add_purchase(
        db,
        actor=actor,
        scenario_id=int(scenario["id"]),
        sku="TUBE-1",
        quantity=5,
        unit_cost_cents=2000,
    )
    assert line["quantity"] == 5
    # Re-adding replaces the line rather than duplicating it.
    add_purchase(
        db,
        actor=actor,
        scenario_id=int(scenario["id"]),
        sku="TUBE-1",
        quantity=5,
        unit_cost_cents=2000,
    )
    assert len(get_scenario(db, int(scenario["id"]))["purchases"]) == 1
    result = run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=AS_OF)
    assert result["projected_revenue_cents"] == 15 * 1000 * 10
    assert result["purchase_cost_cents"] == 10_000
    assert result["net_benefit_cents"] == 50_000 - 10_000
    assert result["stock_out_lines"] == 0
    assert result["utilisation_bp"] == 10_000


def test_purchase_validation_and_remove(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(db, actor=actor, name="Draft")
    scenario_id = int(scenario["id"])
    with pytest.raises(NotFoundError):
        add_purchase(
            db,
            actor=actor,
            scenario_id=scenario_id,
            sku="NOPE-1",
            quantity=1,
            unit_cost_cents=1,
        )
    with pytest.raises(ValidationError):
        add_purchase(
            db,
            actor=actor,
            scenario_id=scenario_id,
            sku="TUBE-1",
            quantity=0,
            unit_cost_cents=1,
        )
    with pytest.raises(ValidationError) as raised:
        remove_purchase(db, actor=actor, scenario_id=scenario_id, sku="TUBE-1")
    assert raised.value.code == "simulation_purchase_missing"
    add_purchase(
        db,
        actor=actor,
        scenario_id=scenario_id,
        sku="TUBE-1",
        quantity=2,
        unit_cost_cents=100,
    )
    remove_purchase(db, actor=actor, scenario_id=scenario_id, sku="TUBE-1")
    assert get_scenario(db, scenario_id)["purchases"] == []


def test_archived_scenario_refuses_run_and_purchases(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(db, actor=actor, name="Old")
    scenario_id = int(scenario["id"])
    archive_scenario(db, actor=actor, scenario_id=scenario_id)
    with pytest.raises(StateError) as raised:
        run_scenario(db, actor=actor, scenario_id=scenario_id, as_of=AS_OF)
    assert raised.value.code == "simulation_scenario_archived"
    with pytest.raises(StateError):
        add_purchase(
            db,
            actor=actor,
            scenario_id=scenario_id,
            sku="TUBE-1",
            quantity=1,
            unit_cost_cents=1,
        )


def test_runs_stored_compared_and_live_data_untouched(db: Database, actor: str) -> None:
    seed(db, actor)
    base = create_scenario(db, actor=actor, name="Base", horizon_weeks=10, history_weeks=8)
    rise = create_scenario(
        db,
        actor=actor,
        name="Rise",
        price_change_bp=1000,
        horizon_weeks=10,
        history_weeks=8,
    )
    first = run_scenario(db, actor=actor, scenario_id=int(base["id"]), as_of=AS_OF)
    second = run_scenario(db, actor=actor, scenario_id=int(rise["id"]), as_of=AS_OF)
    stored = get_run(db, int(second["run_id"]))
    assert stored["projected_revenue_cents"] == 110_000
    assert stored["scenario_reference"] == rise["reference"]
    assert [row["id"] for row in list_runs(db)] == [first["run_id"], second["run_id"]]
    assert len(list_runs(db, scenario_id=int(base["id"]))) == 1
    comparison = compare_runs(db, run_id=int(first["run_id"]), other_run_id=int(second["run_id"]))
    assert comparison["deltas"]["projected_revenue_cents"] == 10_000
    assert comparison["deltas"]["net_benefit_cents"] == 10_000
    assert comparison["deltas"]["utilisation_bp"] == 0
    with pytest.raises(NotFoundError):
        get_run(db, 999)
    # The run mutated nothing operational: stock and hires unchanged.
    with db.read() as conn:
        stock = conn.execute("SELECT stock_total FROM components WHERE sku = 'TUBE-1'").fetchone()[
            0
        ]
        hires = conn.execute("SELECT COUNT(*) FROM hires").fetchone()[0]
    assert stock == 10
    assert hires == 1
