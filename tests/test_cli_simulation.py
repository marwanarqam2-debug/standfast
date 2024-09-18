"""Simulation CLI: text, JSON and exit codes through the entry point."""

from __future__ import annotations

import json


def seed_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--credit-limit", "100000")[0] == 0
    code, _out, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-1",
        "--name",
        "Tube",
        "--category",
        "tube",
        "--stock",
        "10",
        "--weekly-rate",
        "10.00",
    )
    assert code == 0, err


def test_scenario_lifecycle_cli(cli) -> None:
    seed_cli(cli)
    code, out, _err = cli(
        "scenario",
        "add",
        "--name",
        "Rise",
        "--price-change-bp",
        "1000",
        "--horizon-weeks",
        "10",
        "--history-weeks",
        "8",
    )
    assert code == 0
    assert "SCN-000001" in out
    code, out, _err = cli(
        "scenario",
        "purchase-add",
        "1",
        "--sku",
        "TUBE-1",
        "--quantity",
        "5",
        "--unit-cost",
        "20.00",
    )
    assert code == 0
    code, out, _err = cli("scenario", "show", "1", as_json=True)
    assert code == 0
    shown = json.loads(out)
    assert shown["purchases"][0]["unit_cost_cents"] == 2000
    code, out, _err = cli("scenario", "run", "1", "--as-of", "2026-03-02", as_json=True)
    assert code == 0
    result = json.loads(out)
    assert result["label"] == "projection"
    assert result["purchase_cost_cents"] == 10_000
    code, out, _err = cli("scenario", "runs", as_json=True)
    assert code == 0
    assert len(json.loads(out)) == 1
    code, out, _err = cli("scenario", "run-show", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["scenario_reference"] == "SCN-000001"
    code, out, _err = cli("scenario", "compare", "1", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["deltas"]["net_benefit_cents"] == 0
    code, _out, _err = cli("scenario", "purchase-remove", "1", "--sku", "TUBE-1")
    assert code == 0
    code, _out, _err = cli("scenario", "archive", "1")
    assert code == 0
    code, _out, err = cli("scenario", "run", "1", "--as-of", "2026-03-02")
    assert code == 1
    assert "archived" in err


def test_scenario_cli_errors(cli) -> None:
    seed_cli(cli)
    code, _out, err = cli("scenario", "add", "--name", "Bad", "--price-change-bp", "-9001")
    assert code == 2
    assert "basis points" in err
    code, _out, _err = cli("scenario", "show", "999")
    assert code == 1
    code, _out, _err = cli(
        "scenario",
        "purchase-add",
        "1",
        "--sku",
        "TUBE-1",
        "--quantity",
        "1",
        "--unit-cost",
        "not-money",
    )
    assert code == 2  # unusable money is refused before any lookup
    assert cli("scenario", "add", "--name", "Ok")[0] == 0
    code, _out, err = cli(
        "scenario",
        "purchase-add",
        "1",
        "--sku",
        "TUBE-1",
        "--quantity",
        "1",
        "--unit-cost",
        "not-money",
    )
    assert code == 2
    code, out, _err = cli("scenario", "list", as_json=True)
    assert code == 0
    assert [row["name"] for row in json.loads(out)] == ["Ok"]
