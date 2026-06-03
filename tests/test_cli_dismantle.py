"""CLI: dismantle plans end to end, text and JSON."""

from __future__ import annotations

import json


def test_dismantle_cli_flow(cli) -> None:
    code, _out, _err = cli("init")
    assert code == 0
    code, _out, err = cli("customer", "add", "--name", "Acme", "--credit-limit", "100000.00")
    assert code == 0, err
    code, _out, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48",
        "--name",
        "Tube",
        "--category",
        "tube",
        "--stock",
        "100",
        "--weekly-rate",
        "10.00",
        "--replacement-cost",
        "50.00",
    )
    assert code == 0, err
    code, out, err = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-01-05",
        "--expected-end",
        "2026-01-19",
        as_json=True,
    )
    assert code == 0, err
    hire_id = json.loads(out)["id"]
    code, _out, err = cli("hire", "add-line", str(hire_id), "--sku", "TUBE-48", "--quantity", "40")
    assert code == 0, err
    for action in ("reserve", "dispatch"):
        code, _out, err = cli("hire", action, str(hire_id))
        assert code == 0, err
    code, out, err = cli(
        "dismantle",
        "add",
        "--name",
        "Strike",
        "--hire-id",
        str(hire_id),
        "--planned-start",
        "2026-02-02",
        "--planned-end",
        "2026-02-13",
        as_json=True,
    )
    assert code == 0, err
    plan = json.loads(out)
    assert plan["reference"] == "DIS-000001"
    assert plan["recovery"]["issued_quantity"] == 40
    code, out, err = cli(
        "dismantle",
        "step-add",
        "1",
        "--title",
        "Strike all",
        "--kind",
        "standards",
        "--planned-start",
        "2026-02-02",
        "--planned-end",
        "2026-02-13",
        "--weight-bp",
        "10000",
        as_json=True,
    )
    assert code == 0, err
    step_id = json.loads(out)["id"]
    code, _out, err = cli("dismantle", "activate", "1", "--as-of", "2026-02-02")
    assert code == 0, err
    code, _out, err = cli("dismantle", "step-start", str(step_id), "--as-of", "2026-02-02")
    assert code == 0, err
    code, _out, err = cli("dismantle", "step-complete", str(step_id), "--as-of", "2026-02-13")
    assert code == 0, err
    code, out, err = cli(
        "dismantle",
        "recovery",
        "1",
        "--sku",
        "TUBE-48",
        "--recovered-quantity",
        "38",
        "--damaged-quantity",
        "1",
        "--lost-quantity",
        "1",
        "--recorded-on",
        "2026-02-13",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["recovery"]["variance_quantity"] == -2
    code, out, err = cli("dismantle", "complete", "1", "--as-of", "2026-02-13", as_json=True)
    assert code == 0, err
    assert json.loads(out)["status"] == "completed"
    code, out, _err = cli("report", "dismantle-summary", "--as-of", "2026-02-14", as_json=True)
    assert code == 0
    assert json.loads(out)["counts"]["completed"] == 1
    code, out, _err = cli("dismantle", "list")
    assert code == 0
    assert "Strike" in out
