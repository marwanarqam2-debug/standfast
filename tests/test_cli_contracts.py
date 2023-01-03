from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--credit-limit", "100000.00")[0] == 0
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
            "10.00",
            "--replacement-cost",
            "50.00",
        )[0]
        == 0
    )


def test_cli_contract_and_call_off_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "contract",
        "create",
        "--customer-id",
        "1",
        "--title",
        "Framework",
        "--starts",
        "2026-01-01",
        "--ends",
        "2026-12-31",
        "--min-spend",
        "1000.00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["reference"] == "FC-000001"
    assert (
        cli("contract", "rebate-tier", "1", "--threshold", "100.00", "--rebate-bp", "500")[0] == 0
    )
    assert cli("contract", "activate", "1")[0] == 0
    code, out, _ = cli(
        "call-off",
        "create",
        "--contract-id",
        "1",
        "--required-from",
        "2026-03-02",
        "--required-to",
        "2026-03-16",
        "--line",
        "TUBE-1:30",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["reference"] == "CO-000001"
    assert cli("call-off", "place", "1")[0] == 0
    code, out, _ = cli("call-off", "fulfil", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["hire"]["contract_id"] == 1
    code, out, _ = cli("contract", "commitment", "1", "--as-of", "2026-03-31", as_json=True)
    assert code == 0
    assert json.loads(out)["units"] == 0  # draft hire promises nothing yet
    code, out, _ = cli("report", "contract-expiry", "--as-of", "2026-12-01", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["days_remaining"] == 30


def test_cli_contract_errors(cli) -> None:
    seed(cli)
    code, _, err = cli("contract", "show", "999")
    assert code == 1
    assert "contract_not_found" in err
    code, _, err = cli(
        "call-off",
        "create",
        "--contract-id",
        "1",
        "--required-from",
        "2026-03-02",
        "--required-to",
        "2026-03-16",
        "--line",
        "TUBE-1",
    )
    assert code == 2
    assert "call_off_line_format" in err
