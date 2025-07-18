"""Onboarding CLI: text, JSON and exit codes."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_onboarding_cli_flow(cli: CliRunner) -> None:
    cli("init")
    code, out, _ = cli(
        "onboarding",
        "open",
        "--company-name",
        "Acme Scaffolds Ltd",
        "--opened-on",
        "2026-12-26",
        "--credit-limit",
        "5000.00",
        "--site-name",
        "Riverside yard",
        actor="jo",
        as_json=True,
    )
    assert code == 0
    case = json.loads(out)
    assert case["reference"] == "OB-000001"
    assert case["requested_credit_limit_cents"] == 500_000

    for kind in ("credit_check", "insurance_certificate", "site_survey"):
        code, _out, _ = cli(
            "onboarding",
            "check",
            "1",
            "--check-kind",
            kind,
            "--outcome",
            "pass",
            "--detail",
            "satisfactory",
            "--checked-on",
            "2026-12-27",
            actor="sam",
        )
        assert code == 0

    # the opener cannot approve
    code, _out, err = cli("onboarding", "approve", "1", "--approved-on", "2026-12-28", actor="jo")
    assert code == 1 and "onboarding_approve_segregated" in err

    code, out, _ = cli(
        "onboarding",
        "approve",
        "1",
        "--approved-on",
        "2026-12-28",
        actor="sam",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "approved"

    code, out, _ = cli(
        "onboarding",
        "activate",
        "1",
        "--activated-on",
        "2026-12-29",
        actor="sam",
        as_json=True,
    )
    assert code == 0
    activated = json.loads(out)
    assert activated["status"] == "activated"
    assert activated["customer"]["name"] == "Acme Scaffolds Ltd"

    code, out, _ = cli("onboarding", "list")
    assert code == 0 and "OB-000001" in out
    code, out, _ = cli("report", "onboarding", "--as-of", "2026-12-29", as_json=True)
    assert code == 0 and json.loads(out)["by_status"]["activated"] == 1


def test_onboarding_cli_errors(cli: CliRunner) -> None:
    cli("init")
    code, _out, err = cli("onboarding", "show", "99")
    assert code == 1 and "onboarding_case_not_found" in err
    code, _out, err = cli(
        "onboarding",
        "open",
        "--company-name",
        "Acme",
        "--opened-on",
        "2026-12-26",
        "--email",
        "not-an-email",
    )
    assert code == 2 and "email_invalid" in err
