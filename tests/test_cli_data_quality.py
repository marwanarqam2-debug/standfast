"""Data-quality CLI: text, JSON, exit codes."""

from __future__ import annotations

import json

from tests.conftest import CliRunner


def test_data_quality_cli_flow(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "No Email Ltd")[0] == 0
    code, out, err = cli("data-quality", "install-standard", as_json=True)
    assert code == 0, err
    assert len(json.loads(out)["created"]) == 9
    code, out, err = cli("data-quality", "run", "--run-on", "2026-12-27", as_json=True)
    assert code == 0, err
    run = json.loads(out)
    assert run["rules_evaluated"] == 9
    assert run["warning_count"] >= 1
    # an error-severity violation makes the run a negative answer
    assert (
        cli(
            "data-quality",
            "rule-create",
            "--code",
            "email-error",
            "--name",
            "Email required",
            "--check-kind",
            "customer_missing_email",
            "--severity",
            "error",
        )[0]
        == 0
    )
    code, out, err = cli("data-quality", "run", "--run-on", "2026-12-28", as_json=True)
    assert code == 1, err
    assert json.loads(out)["error_count"] == 1
    code, out, err = cli("data-quality", "summary", as_json=True)
    assert code == 0, err
    assert json.loads(out)["rules_enabled"] == 10
    code, out, err = cli("data-quality", "trend", as_json=True)
    assert code == 0, err
    assert json.loads(out)[0]["violation_delta"] is None
    code, out, err = cli("report", "data-quality")
    assert code == 0, err
    assert "rules_enabled" in out


def test_data_quality_cli_rule_create(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, out, err = cli(
        "data-quality",
        "rule-create",
        "--code",
        "stale-hire",
        "--name",
        "Draft hires not stale",
        "--check-kind",
        "stale_draft_hire",
        "--threshold-days",
        "14",
        "--severity",
        "info",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["threshold_days"] == 14
    code, out, err = cli("data-quality", "run", "--run-on", "2026-12-27", as_json=True)
    assert code == 0, err
    assert json.loads(out)["violation_count"] == 0
