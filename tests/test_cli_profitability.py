"""Profitability CLI through the real entry point, seeded hire."""

from __future__ import annotations

import json

from tests.conftest import CliRunner


def _seed_hire(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    code, _, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48-3M",
        "--name",
        "Steel tube 3.0 m",
        "--category",
        "tube",
        "--stock",
        "100",
        "--weekly-rate",
        "50.00",
        "--replacement-cost",
        "18.00",
    )
    assert code == 0, err
    code, _, err = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-04-06",
        "--expected-end",
        "2026-04-20",
        as_json=True,
    )
    assert code == 0, err
    assert cli("hire", "add-line", "1", "--sku", "TUBE-48-3M", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0


def test_profitability_cli(cli: CliRunner) -> None:
    _seed_hire(cli)
    code, out, err = cli("costing", "profitability", "1", as_json=True)
    assert code == 0, err
    report = json.loads(out)
    # 2 weeks * 10 * 5000c, no cost elements recorded yet
    assert report["revenue_cents"] == 100_000
    assert report["margin_cents"] == 100_000
    assert report["margin_bp"] == 10_000
    assert report["loss_making"] is False
    code, out, err = cli("costing", "profitability", "1")
    assert code == 0, err
    assert "SF-000001" in out
    code, out, err = cli("report", "margin-distribution", as_json=True)
    assert code == 0, err
    assert json.loads(out)["hire_count"] == 1
    code, out, err = cli("report", "loss-making-hires", as_json=True)
    assert code == 0, err
    assert json.loads(out)["loss_making_count"] == 0
    code, out, err = cli("report", "customer-profitability", as_json=True)
    assert code == 0, err
    customers = json.loads(out)["customers"]
    assert customers[0]["customer_name"] == "Acme Builders"
    assert customers[0]["margin_cents"] == 100_000
    code, _, err = cli("costing", "profitability", "99", as_json=True)
    assert code == 1
    assert "hire_not_found" in err
