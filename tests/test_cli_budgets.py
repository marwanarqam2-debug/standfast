"""CLI: budget, costing and margin commands, text and JSON, exit codes."""

from __future__ import annotations

import json


def test_cli_budget_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "budget",
        "create",
        "--name",
        "FY27 plan",
        "--start-month",
        "2026-04",
        "--months",
        "3",
        as_json=True,
    )
    assert code == 0
    budget = json.loads(out)
    assert budget["reference"] == "BUD-000001"
    budget_id = str(budget["id"])
    code, out, _ = cli(
        "budget",
        "spread",
        budget_id,
        "--category",
        "hire_revenue",
        "--total",
        "3000.00",
        as_json=True,
    )
    assert code == 0
    assert [row["amount_cents"] for row in json.loads(out)] == [100_000, 100_000, 100_000]
    code, out, _ = cli(
        "budget",
        "line",
        budget_id,
        "--category",
        "labour",
        "--month",
        "2026-04",
        "--amount",
        "400.00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["amount_cents"] == 40_000
    code, out, _ = cli("budget", "activate", budget_id, as_json=True)
    assert code == 0 and json.loads(out)["status"] == "active"
    # Lines freeze once active: a further edit is a conflict, exit 1.
    code, _, err = cli(
        "budget",
        "line",
        budget_id,
        "--category",
        "labour",
        "--month",
        "2026-05",
        "--amount",
        "1.00",
    )
    assert code == 1 and err
    code, out, _ = cli("report", "budget-variance", budget_id, as_json=True)
    assert code == 0
    variance = json.loads(out)
    assert variance["budget_surplus_cents"] == 260_000
    code, out, _ = cli(
        "report", "budget-forecast", budget_id, "--as-of", "2026-05-15", as_json=True
    )
    assert code == 0
    assert json.loads(out)["elapsed_months"] == ["2026-04", "2026-05"]
    code, out, _ = cli("budget", "list")
    assert code == 0 and "BUD-000001" in out
    code, out, _ = cli("budget", "show", budget_id)
    assert code == 0 and "FY27 plan" in out


def test_cli_costing_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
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
            "100",
            "--weekly-rate",
            "5.00",
            "--replacement-cost",
            "18.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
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
    assert code == 0, out
    hire_id = str(json.loads(out)["id"])
    assert cli("hire", "add-line", hire_id, "--sku", "TUBE-1", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", hire_id)[0] == 0
    code, out, _ = cli(
        "costing",
        "estimate",
        "--hire-id",
        hire_id,
        "--labour",
        "100.00",
        "--transport",
        "45.00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["total_cents"] == 14_500
    code, out, _ = cli("costing", "hire", hire_id, as_json=True)
    assert code == 0
    costing = json.loads(out)
    assert costing["actual_total_cents"] == 0
    assert costing["estimated_total_cents"] == 14_500
    code, out, _ = cli("report", "costing-margin", as_json=True)
    assert code == 0
    assert json.loads(out)["hires"][0]["hire_id"] == int(hire_id)
    # Exactly one subject: both flags is unusable input, exit 2.
    code, _, _ = cli("costing", "estimate", "--hire-id", hire_id, "--job-id", "1")
    assert code == 2
    code, _, _ = cli("costing", "hire", "999")
    assert code == 1
