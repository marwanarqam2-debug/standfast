"""Component testing CLI end to end."""

from __future__ import annotations

import json


def test_testing_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, _, _ = cli(
        "component",
        "add",
        "--sku",
        "COUPLER-1",
        "--name",
        "Double coupler",
        "--category",
        "coupler",
        "--stock",
        "100",
    )
    assert code == 0
    code, out, _ = cli(
        "testing",
        "regime-add",
        "--code",
        "CV",
        "--name",
        "Coupler visual",
        "--kind",
        "visual",
        "--method",
        "visual inspection",
        "--interval-days",
        "180",
        "--category",
        "coupler",
        as_json=True,
    )
    assert code == 0
    regime_id = json.loads(out)["id"]
    code, out, _ = cli("report", "testing-overdue", "--as-of", "2026-12-25", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["state"] == "never_tested"
    code, out, _ = cli(
        "testing",
        "record",
        "--sku",
        "COUPLER-1",
        "--quantity-tested",
        "40",
        "--quantity-failed",
        "3",
        "--tester",
        "pat",
        "--tested-on",
        "2026-12-25",
        "--regime-id",
        str(regime_id),
        as_json=True,
    )
    assert code == 0
    record = json.loads(out)
    assert record["reference"] == "TEST-000001"
    assert record["stock_quarantined"] == 3
    code, out, _ = cli("report", "quarantine", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["stock_quarantined"] == 3
    code, out, _ = cli("testing", "list", "--sku", "COUPLER-1")
    assert code == 0
    assert "TEST-000001" in out
    code, out, _ = cli("report", "testing-due", "--as-of", "2026-12-26", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["state"] == "current"


def test_testing_cli_errors(cli) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli(
        "testing",
        "regime-add",
        "--code",
        "X",
        "--name",
        "x",
        "--kind",
        "visual",
        "--method",
        "look",
        "--interval-days",
        "30",
    )
    assert code == 2
    assert "exactly one" in err
    code, _, _ = cli("testing", "show", "99")
    assert code == 1
