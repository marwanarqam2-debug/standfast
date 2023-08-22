"""CLI: kit commands, text and JSON, exit codes."""

from __future__ import annotations

import json


def test_cli_kit_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    for sku, stock, rate in (("TUBE-3", "100", "1.00"), ("CPLR-RA", "40", "0.50")):
        code, _, err = cli(
            "component",
            "add",
            "--sku",
            sku,
            "--name",
            sku,
            "--category",
            "tube",
            "--stock",
            stock,
            "--weekly-rate",
            rate,
        )
        assert code == 0, err
    code, out, _ = cli(
        "kit",
        "create",
        "--code",
        "TOWER-6",
        "--name",
        "6 m tower",
        "--discount-bp",
        "1000",
        as_json=True,
    )
    assert code == 0
    kit = json.loads(out)
    assert kit["code"] == "TOWER-6" and kit["item_count"] == 0
    kit_id = str(kit["id"])
    assert cli("kit", "item-set", kit_id, "--sku", "TUBE-3", "--quantity", "8")[0] == 0
    assert cli("kit", "item-set", kit_id, "--sku", "CPLR-RA", "--quantity", "16")[0] == 0
    code, out, _ = cli("kit", "availability", kit_id, as_json=True)
    assert code == 0
    availability = json.loads(out)
    assert availability["available_kits"] == 2
    assert availability["limiting_skus"] == ["CPLR-RA"]
    code, out, _ = cli("kit", "pick-list", kit_id, "--quantity", "3", as_json=True)
    assert code == 0 and json.loads(out)["fulfillable"] is False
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
    assert code == 0, out
    hire_id = str(json.loads(out)["id"])
    code, out, _ = cli(
        "kit", "apply-hire", kit_id, "--hire-id", hire_id, "--quantity", "2", as_json=True
    )
    assert code == 0
    lines = {line["sku"]: line for line in json.loads(out)["lines"]}
    assert lines["TUBE-3"]["quantity"] == 16
    assert lines["TUBE-3"]["weekly_rate_cents"] == 90
    code, out, _ = cli("report", "kit-returns", "--hire-id", hire_id, as_json=True)
    assert code == 0
    assert json.loads(out)["outstanding_units"] == 48
    code, out, _ = cli("kit", "list")
    assert code == 0 and "TOWER-6" in out
    # Errors keep the contract: unknown kit is exit 1, bad discount exit 2.
    assert cli("kit", "show", "999")[0] == 1
    assert cli("kit", "create", "--code", "X-1", "--name", "X", "--discount-bp", "10001")[0] == 2
