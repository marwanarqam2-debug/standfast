"""Hire-extension CLI end to end: text, JSON and exit codes."""

from __future__ import annotations

import json


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "50",
            "--weekly-rate",
            "10.00",
            "--replacement-cost",
            "50.00",
        )[0]
        == 0
    )
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-01-19",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-48", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0


def test_extension_cli_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "hire-extension",
        "add",
        "--hire-id",
        "1",
        "--requested-by",
        "Jo at Acme",
        "--requested-on",
        "2026-01-12",
        "--requested-end",
        "2026-02-02",
        "--reason",
        "brickwork overran",
        as_json=True,
    )
    assert code == 0
    request = json.loads(out)
    assert request["reference"] == "EXT-000001"
    assert request["extension_charge_cents"] == 20_000

    code, out, err = cli(
        "hire-extension", "approve", "1", "--decided-on", "2026-01-13", as_json=True
    )
    assert code == 1
    assert json.loads(err)["error"]["code"] == "extension_decision_segregated"

    code, out, _ = cli(
        "hire-extension",
        "approve",
        "1",
        "--decided-on",
        "2026-01-13",
        actor="lee",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["status"] == "approved"

    code, out, _ = cli("hire-extension", "apply", "1", "--applied-on", "2026-01-14", actor="lee")
    assert code == 0
    assert "reference=EXT-000001" in out
    assert "status=applied" in out
    assert "extension_charge=200.00" in out

    code, out, _ = cli("hire", "show", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["expected_end_date"] == "2026-02-02"

    code, out, _ = cli("hire-extension", "list", "--status", "applied", as_json=True)
    assert code == 0
    assert [row["reference"] for row in json.loads(out)] == ["EXT-000001"]
    code, out, _ = cli("report", "extension-summary", "--as-of", "2026-01-15", as_json=True)
    assert code == 0
    summary = json.loads(out)
    assert summary["applied_charge_cents"] == 20_000
    assert summary["approval_rate_bp"] == 10_000
    code, out, _ = cli("report", "extension-ageing", "--as-of", "2026-01-15")
    assert code == 0
    assert out.strip() == "(none)"


def test_extension_cli_errors(cli) -> None:
    seed(cli)
    code, _, err = cli("hire-extension", "show", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "extension_request_not_found"
    code, _, err = cli(
        "hire-extension",
        "add",
        "--hire-id",
        "1",
        "--requested-by",
        "Jo",
        "--requested-end",
        "2026-01-19",
        "--reason",
        "same end",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "hire_extension_not_later"
    code, _, err = cli(
        "hire-extension",
        "add",
        "--hire-id",
        "1",
        "--requested-by",
        "Jo",
        "--requested-end",
        "not-a-date",
        "--reason",
        "bad date",
        as_json=True,
    )
    assert code == 2
    assert "date" in err
