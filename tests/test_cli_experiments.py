"""CLI: pricing experiments end to end, text and JSON."""

from __future__ import annotations

import json


def test_experiment_cli_flow(cli) -> None:
    code, _out, _err = cli("init")
    assert code == 0
    for name in ("Control", "Variant"):
        code, out, _err = cli("pricing", "list-create", "--name", name, as_json=True)
        assert code == 0, out
        list_id = json.loads(out)["id"]
        code, _out, _err = cli("pricing", "list-status", str(list_id), "active")
        assert code == 0
    for n in range(6):
        code, _out, _err = cli("customer", "add", "--name", f"Customer {n}")
        assert code == 0
    code, out, err = cli(
        "experiment",
        "add",
        "--name",
        "Spring",
        "--hypothesis",
        "variant lifts",
        "--control-price-list-id",
        "1",
        "--variant-price-list-id",
        "2",
        "--allocation-bp",
        "5000",
        "--starts-on",
        "2027-01-01",
        "--ends-on",
        "2027-03-31",
        "--salt",
        "spring",
        as_json=True,
    )
    assert code == 0, err
    experiment = json.loads(out)
    assert experiment["reference"] == "EXP-000001"
    code, out, err = cli(
        "experiment", "assign-all", "1", "--assigned-on", "2027-01-01", as_json=True
    )
    assert code == 0, err
    assigned = json.loads(out)
    assert assigned["assigned_control"] + assigned["assigned_variant"] == 6
    code, out, err = cli("experiment", "start", "1", "--started-on", "2027-01-01", as_json=True)
    assert code == 0, err
    assert json.loads(out)["status"] == "running"
    code, out, err = cli(
        "experiment",
        "outcome",
        "1",
        "--customer-id",
        "1",
        "--revenue",
        "100.00",
        "--recorded-on",
        "2027-02-01",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["revenue_cents"] == 10_000
    # Creator cannot conclude; a second actor can.
    code, _out, err = cli(
        "experiment",
        "conclude",
        "1",
        "--decision",
        "adopt",
        "--conclusion",
        "variant wins",
        "--concluded-on",
        "2027-03-31",
    )
    assert code == 1
    assert "segregat" in err or "creator" in err
    code, out, err = cli(
        "experiment",
        "conclude",
        "1",
        "--decision",
        "adopt",
        "--conclusion",
        "variant wins",
        "--concluded-on",
        "2027-03-31",
        actor="pat",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli("experiment", "apply", "1", actor="pat", as_json=True)
    assert code == 0, err
    assert json.loads(out)["status"] == "applied"
    code, out, _err = cli("report", "experiment-summary", "--as-of", "2027-04-01", as_json=True)
    assert code == 0
    assert json.loads(out)["counts"]["applied"] == 1
    code, out, _err = cli("experiment", "list")
    assert code == 0
    assert "Spring" in out
