"""CLI: policy and claim commands, text and JSON, exit codes."""

from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):  # type: ignore[no-untyped-def]
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):  # type: ignore[no-untyped-def]
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def test_cli_policy_claim_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "policy",
        "create",
        "--kind",
        "plant",
        "--insurer",
        "Acme Mutual",
        "--policy-number",
        "PN-1",
        "--cover-limit",
        "10000.00",
        "--excess",
        "500.00",
        "--premium",
        "1200.00",
        "--valid-from",
        "2026-01-01",
        "--valid-to",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0
    policy = json.loads(out)
    assert policy["reference"] == "POL-000001"
    code, out, _ = cli(
        "claim",
        "notify",
        "--policy-id",
        str(policy["id"]),
        "--occurred",
        "2026-03-01",
        "--notified",
        "2026-03-04",
        "--description",
        "damage",
        "--amount",
        "4000.00",
        as_json=True,
    )
    assert code == 0
    claim = json.loads(out)
    code, out, _ = cli(
        "claim",
        "settle",
        str(claim["id"]),
        "--settled-on",
        "2026-04-01",
        "--amount",
        "3500.00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["excess_applied_cents"] == 50_000
    code, out, _ = cli("report", "claims-ratio", "--year", "2026", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["settled_cents"] == 350_000
    code, out, _ = cli(
        "report",
        "cover-check",
        "--kind",
        "plant",
        "--value",
        "20000.00",
        "--as-of",
        "2026-06-01",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["covered"] is False
    code, out, _ = cli("policy", "list", "--as-of", "2026-06-01")
    assert code == 0 and "POL-000001" in out


def test_cli_insurance_errors(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, _, err = cli("policy", "show", "99", as_json=True)
    assert code == 1
    assert "policy_not_found" in err
    code, _, _ = cli(
        "policy",
        "create",
        "--kind",
        "plant",
        "--insurer",
        "A",
        "--policy-number",
        "P",
        "--cover-limit",
        "10.00",
        "--excess",
        "10.00",
        "--valid-from",
        "2026-01-01",
        "--valid-to",
        "2026-12-31",
    )
    assert code == 2
