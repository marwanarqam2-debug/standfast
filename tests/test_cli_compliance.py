"""Compliance CLI: add/list/complete/sync/calendar, text and JSON."""

from __future__ import annotations

import json

import pytest


def test_compliance_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "compliance",
        "add",
        "--kind",
        "insurance",
        "--title",
        "Plant cover",
        "--owner",
        "ops",
        "--due-on",
        "2026-12-20",
        "--recurrence-months",
        "12",
        "--as-of",
        "2026-12-25",
        as_json=True,
    )
    assert code == 0
    created = json.loads(out)
    assert created["state"] == "overdue"
    code, out, _ = cli("compliance", "calendar", "--as-of", "2026-12-25", as_json=True)
    assert code == 0
    assert json.loads(out)["counts"]["overdue"] == 1
    code, out, _ = cli(
        "compliance",
        "complete",
        str(created["id"]),
        "--as-of",
        "2026-12-25",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["next_obligation"]["due_on"] == "2027-12-20"
    code, out, _ = cli("compliance", "sync", as_json=True)
    assert code == 0
    assert json.loads(out)["created"] == 0
    code, out, _ = cli("report", "compliance-owners", "--as-of", "2026-12-25", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["owner"] == "ops"


def test_compliance_cli_text_and_errors(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "compliance",
        "add",
        "--kind",
        "policy_review",
        "--title",
        "RAMS review",
        "--owner",
        "safety",
        "--due-on",
        "2027-03-01",
    )
    assert code == 0
    assert "RAMS review" in out
    code, _, err = cli("compliance", "show", "999")
    assert code == 1
    assert "does not exist" in err
    with pytest.raises(SystemExit) as excinfo:
        cli(
            "compliance",
            "add",
            "--kind",
            "tax",
            "--title",
            "X",
            "--owner",
            "ops",
            "--due-on",
            "2027-01-01",
        )
    assert excinfo.value.code == 2
