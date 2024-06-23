"""Service-request CLI end to end."""

from __future__ import annotations

import json

import pytest


def test_request_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli("customer", "add", "--name", "Acme Builders", as_json=True)
    assert code == 0
    customer_id = json.loads(out)["id"]
    code, out, _ = cli(
        "request",
        "add",
        "--customer-id",
        str(customer_id),
        "--kind",
        "repair",
        "--title",
        "Bent guardrail",
        "--priority",
        "urgent",
        "--requested-on",
        "2026-12-25",
        as_json=True,
    )
    assert code == 0
    request = json.loads(out)
    assert request["reference"] == "REQ-000001"
    assert request["sla_due_on"] == "2026-12-27"
    request_id = str(request["id"])
    code, out, _ = cli("request", "triage", request_id, as_json=True)
    assert code == 0
    assert json.loads(out)["status"] == "triaged"
    code, out, _ = cli(
        "request",
        "convert",
        request_id,
        "--scheduled-date",
        "2026-12-28",
        as_json=True,
    )
    assert code == 0
    converted = json.loads(out)
    assert converted["status"] == "scheduled"
    assert converted["job_reference"]
    code, out, _ = cli("report", "request-ageing", "--as-of", "2026-12-26", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["age_bucket"] == "0-2"
    code, out, _ = cli(
        "request",
        "complete",
        request_id,
        "--completed-on",
        "2026-12-28",
        "--outcome-notes",
        "Replaced",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["sla_state"] == "missed"
    code, out, _ = cli(
        "report",
        "request-sla",
        "--period-start",
        "2026-12-01",
        "--period-end",
        "2026-12-31",
        "--as-of",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0
    repair = next(row for row in json.loads(out) if row["kind"] == "repair")
    assert repair["sla_missed"] == 1
    assert repair["sla_attainment_bp"] == 0


def test_request_cli_errors(cli) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli(
        "request",
        "add",
        "--customer-id",
        "999",
        "--kind",
        "repair",
        "--title",
        "Fix",
    )
    assert code == 1
    assert "does not exist" in err
    code, _, _ = cli("request", "show", "999")
    assert code == 1
    with pytest.raises(SystemExit) as raised:
        cli("request", "add", "--customer-id", "1", "--kind", "bogus", "--title", "Fix")
    assert raised.value.code == 2
