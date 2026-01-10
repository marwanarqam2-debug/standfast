"""Lifecycle CLI: text, JSON, exit codes."""

from __future__ import annotations

import json

import pytest
from tests.conftest import CliRunner


def test_lifecycle_cli_flow(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48",
        "--name",
        "Tube 48mm",
        "--category",
        "tube",
        "--stock",
        "100",
        "--replacement-cost",
        "12",
    )
    assert code == 0, err
    code, out, err = cli(
        "lifecycle",
        "record",
        "--sku",
        "TUBE-48",
        "--kind",
        "acquired",
        "--quantity",
        "100",
        "--occurred-on",
        "2016-01-01",
        "--unit-cost-cents",
        "900",
        "--supplier-name",
        "SteelCo",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["kind"] == "acquired"
    code, out, err = cli("lifecycle", "set-life", "--sku", "TUBE-48", "--years", "10", as_json=True)
    assert code == 0, err
    assert json.loads(out)["expected_life_years"] == 10
    code, out, err = cli("lifecycle", "show", "--sku", "TUBE-48", as_json=True)
    assert code == 0, err
    shown = json.loads(out)
    assert shown["in_service_quantity"] == 100
    assert len(shown["events"]) == 1
    code, out, err = cli("lifecycle", "age-profile", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, err
    profile = json.loads(out)
    assert profile["components"][0]["life_status"] == "past_expected_life"
    code, out, err = cli(
        "lifecycle",
        "forecast",
        "--as-of",
        "2026-06-01",
        "--years",
        "3",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["total_capital_cents"] == 100 * 1_200
    code, out, err = cli("lifecycle", "summary", "--as-of", "2026-06-01")
    assert code == 0, err
    assert "past_expected_life" in out or "capital_at_risk" in out
    code, out, err = cli("report", "lifecycle-age", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, err
    assert json.loads(out)["component_count"] == 1


def test_lifecycle_cli_errors(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, _, _ = cli(
        "lifecycle",
        "record",
        "--sku",
        "NOPE",
        "--kind",
        "acquired",
        "--quantity",
        "1",
        "--occurred-on",
        "2020-01-01",
    )
    assert code == 1  # not found: a negative answer, not unusable input
    with pytest.raises(SystemExit) as raised:
        cli(
            "lifecycle",
            "record",
            "--sku",
            "NOPE",
            "--kind",
            "lost",
            "--quantity",
            "1",
            "--occurred-on",
            "2020-01-01",
        )
    assert raised.value.code == 2
    code, out, _ = cli("lifecycle", "events", as_json=True)
    assert code == 0
    assert json.loads(out) == []
