"""CLI: capacity plan commands through the real entry point."""

from __future__ import annotations

import json


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North")[0] == 0
    assert cli("yard", "add", "--name", "South")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1", "--capacity", "100")[0] == 0
    assert cli("location", "add", "--yard-id", "2", "--code", "B1", "--capacity", "100")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "200",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-1",
            "--location-id",
            "1",
            "--quantity",
            "90",
        )[0]
        == 0
    )


def test_capacity_cli_round_trip(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "capacity",
        "add",
        "--name",
        "Winter",
        "--as-of",
        "2026-12-20",
        "--growth-bp",
        "2000",
        as_json=True,
    )
    assert code == 0, err
    plan = json.loads(out)
    assert plan["total_overflow_units"] == 8
    code, out, _ = cli("capacity", "overflow", "1", as_json=True)
    assert code == 0 and json.loads(out)["total_overflow_units"] == 8
    code, out, _ = cli("capacity", "suggestions", "1", as_json=True)
    assert code == 0 and json.loads(out)[0]["quantity"] == 8
    code, out, _ = cli("capacity", "apply", "1", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "applied"
    code, _out, _err = cli("capacity", "apply", "1")
    assert code == 1
