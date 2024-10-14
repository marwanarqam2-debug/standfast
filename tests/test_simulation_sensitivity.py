"""Sensitivity sweep: exact steps, nothing stored."""

from __future__ import annotations

import json
from datetime import date

import pytest
from tests.test_simulation import AS_OF, seed

from standfast.errors import ValidationError
from standfast.simulation import (
    add_purchase,
    archive_scenario,
    create_scenario,
    get_scenario,
    list_runs,
    run_scenario,
)
from standfast.simulation_reports import clone_scenario, sensitivity
from standfast.store import Database


def test_sensitivity_steps_exact(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(db, actor=actor, name="Sweep", horizon_weeks=10, history_weeks=8)
    result = sensitivity(
        db,
        scenario_id=int(scenario["id"]),
        as_of=AS_OF,
        price_steps_bp=[1000, 0, -1000, 1000],
    )
    assert result["label"] == "projection"
    steps = result["steps"]
    assert [row["price_change_bp"] for row in steps] == [-1000, 0, 1000]
    assert [row["projected_revenue_cents"] for row in steps] == [90_000, 100_000, 110_000]
    assert list_runs(db) == []  # sweep stores nothing


def test_sensitivity_validation(db: Database, actor: str) -> None:
    scenario = create_scenario(db, actor=actor, name="Sweep")
    with pytest.raises(ValidationError):
        sensitivity(db, scenario_id=int(scenario["id"]), as_of=AS_OF, price_steps_bp=[])
    with pytest.raises(ValidationError):
        sensitivity(
            db,
            scenario_id=int(scenario["id"]),
            as_of=AS_OF,
            price_steps_bp=list(range(26)),
        )
    with pytest.raises(ValidationError):
        sensitivity(
            db,
            scenario_id=int(scenario["id"]),
            as_of=date(2026, 3, 2),
            price_steps_bp=[-9001],
        )


def test_sensitivity_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("scenario", "add", "--name", "Sweep")[0] == 0
    code, out, err = cli(
        "scenario",
        "sensitivity",
        "1",
        "--steps=-1000,0,1000",
        "--as-of",
        "2026-03-02",
        as_json=True,
    )
    assert code == 0, err
    assert len(json.loads(out)["steps"]) == 3
    code, _out, err = cli("scenario", "sensitivity", "1", "--steps", "abc")
    assert code == 2


def test_clone_scenario_copies_purchases_not_runs(db: Database, actor: str) -> None:
    seed(db, actor)
    scenario = create_scenario(db, actor=actor, name="Original", price_change_bp=500)
    add_purchase(
        db,
        actor=actor,
        scenario_id=int(scenario["id"]),
        sku="TUBE-1",
        quantity=2,
        unit_cost_cents=2000,
    )
    run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=AS_OF)
    archive_scenario(db, actor=actor, scenario_id=int(scenario["id"]))
    clone = clone_scenario(db, actor=actor, scenario_id=int(scenario["id"]), name="Copy")
    assert clone["status"] == "draft"
    assert clone["reference"] != scenario["reference"]
    assert clone["purchase_lines"] == 1
    shown = get_scenario(db, int(clone["id"]))
    assert shown["purchases"][0]["quantity"] == 2
    assert shown["runs"] == []


def test_sensitivity_refuses_archived(db: Database, actor: str) -> None:
    from standfast.errors import StateError

    scenario = create_scenario(db, actor=actor, name="Old")
    archive_scenario(db, actor=actor, scenario_id=int(scenario["id"]))
    with pytest.raises(StateError):
        sensitivity(db, scenario_id=int(scenario["id"]), as_of=AS_OF, price_steps_bp=[0])
