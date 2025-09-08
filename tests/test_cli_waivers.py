"""Waiver CLI: product, attach, claim, income through the entry point."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_waiver_cli_flow(cli: CliRunner) -> None:
    cli("init")
    cli("customer", "add", "--name", "Acme")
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
        "100",
        "--weekly-rate",
        "50.00",
        "--replacement-cost",
        "18.00",
    )
    code, out, _ = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2027-01-04",
        "--expected-end",
        "2027-01-18",
        as_json=True,
    )
    assert code == 0
    hire_id = str(json.loads(out)["id"])
    assert cli("hire", "add-line", hire_id, "--sku", "TUBE-1", "--quantity", "10")[0] == 0
    code, out, _ = cli(
        "waiver",
        "product-create",
        "--code",
        "STD",
        "--name",
        "Standard",
        "--rate-bp",
        "500",
        "--excess",
        "100.00",
        "--cap",
        "300.00",
        "--aggregate-cap",
        "400.00",
        as_json=True,
    )
    assert code == 0
    product_id = str(json.loads(out)["id"])
    code, out, _ = cli(
        "waiver",
        "attach",
        "--hire-id",
        hire_id,
        "--product-id",
        product_id,
        "--attached-on",
        "2027-01-04",
        as_json=True,
    )
    assert code == 0
    waiver = json.loads(out)
    assert waiver["premium_cents"] == 5000
    code, out, _ = cli(
        "waiver",
        "claim",
        str(waiver["id"]),
        "--claim-on",
        "2027-01-10",
        "--damage",
        "500.00",
        "--description",
        "bent tubes",
        as_json=True,
    )
    assert code == 0
    claim = json.loads(out)
    assert claim["offset_cents"] == 30000
    assert claim["customer_pays_cents"] == 10000
    code, out, _ = cli("report", "waiver-income", as_json=True)
    assert code == 0
    assert json.loads(out)["totals"]["net_cents"] == 5000 - 30000
    code, out, _ = cli("waiver", "list")
    assert code == 0
    assert "WVR-000001" in out


def test_waiver_cli_errors(cli: CliRunner) -> None:
    cli("init")
    code, _out, err = cli("waiver", "show", "99")
    assert code == 1
    assert "does not exist" in err
    code, _out, _err = cli(
        "waiver",
        "product-create",
        "--code",
        "BAD",
        "--name",
        "Bad",
        "--rate-bp",
        "10001",
    )
    assert code == 2
