"""Approval CLI: text, JSON, exit codes through the real entry point."""

from __future__ import annotations

import json

from tests.conftest import CliRunner


def _seed(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli("customer", "add", "--name", "Acme", "--credit-limit", "1000")
    assert code == 0, err


def test_approval_cli_flow(cli: CliRunner) -> None:
    _seed(cli)
    code, out, err = cli(
        "approval",
        "create",
        "--subject-kind",
        "credit_limit",
        "--subject-id",
        "1",
        "--title",
        "Raise credit limit",
        "--step",
        "role:manager",
        "--step",
        "named:jo",
        "--requested-on",
        "2026-12-27",
        "--expires-on",
        "2027-01-10",
        "--amount-cents",
        "5000",
        as_json=True,
    )
    assert code == 0, err
    chain = json.loads(out)
    assert chain["reference"] == "APR-000001"
    assert chain["amount_cents"] == 500_000

    # the requester (sam) cannot decide; exit code is a negative answer
    code, _, _ = cli(
        "approval",
        "decide",
        "1",
        "--decision",
        "approve",
        "--decided-on",
        "2026-12-27",
        "--as-role",
        "manager",
    )
    assert code == 1
    code, out, err = cli(
        "approval",
        "decide",
        "1",
        "--decision",
        "approve",
        "--decided-on",
        "2026-12-27",
        "--as-role",
        "manager",
        actor="pat",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["current_step"] == 2
    code, out, err = cli(
        "approval",
        "decide",
        "1",
        "--decision",
        "approve",
        "--decided-on",
        "2026-12-28",
        actor="jo",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["status"] == "approved"
    code, out, err = cli("approval", "apply", "1", "--applied-on", "2026-12-28", as_json=True)
    assert code == 0, err
    code, out, err = cli("customer", "show", "1", as_json=True)
    assert code == 0, err
    assert json.loads(out)["credit_limit_cents"] == 500_000

    code, out, err = cli("approval", "summary", "--as-of", "2026-12-28", as_json=True)
    assert code == 0, err
    assert json.loads(out)["approval_rate_bp"] == 10_000
    code, out, err = cli("report", "approval-ageing", "--as-of", "2026-12-28")
    assert code == 0, err
    assert "pending" in out


def test_approval_cli_delegation_and_errors(cli: CliRunner) -> None:
    _seed(cli)
    code, out, err = cli(
        "approval",
        "delegate",
        "--delegator",
        "jo",
        "--delegate",
        "kim",
        "--starts-on",
        "2026-12-27",
        "--ends-on",
        "2027-01-03",
        "--reason",
        "annual leave",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["delegate"] == "kim"
    code, out, err = cli("approval", "delegations", "--as-of", "2026-12-30", as_json=True)
    assert code == 0, err
    assert json.loads(out)[0]["is_active"] is True
    # unusable input: unknown chain
    code, _, _ = cli("approval", "show", "99")
    assert code == 1
    # invalid step spec
    code, _, _ = cli(
        "approval",
        "create",
        "--subject-kind",
        "credit_limit",
        "--subject-id",
        "1",
        "--title",
        "Raise",
        "--step",
        "boss",
        "--requested-on",
        "2026-12-27",
        "--expires-on",
        "2027-01-10",
        "--amount-cents",
        "5000",
    )
    assert code == 2
