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
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    code, _, _ = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48-3M",
        "--name",
        "Steel tube 3.0 m",
        "--category",
        "tube",
        "--stock",
        "100",
        "--weekly-rate",
        "0.85",
        "--replacement-cost",
        "18.00",
    )
    assert code == 0


def test_readme_quick_start(cli) -> None:
    seed(cli)
    code, out, _ = cli("stock", "list")
    assert code == 0
    assert "TUBE-48-3M" in out
    assert "available=100" in out


def test_json_output_and_hire_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-01-05",
        "--expected-end",
        "2026-01-19",
        "--deposit",
        "500.00",
        as_json=True,
    )
    assert code == 0
    hire = json.loads(out)
    assert hire["reference"] == "SF-000001"
    assert hire["deposit_cents"] == 50000

    assert cli("hire", "add-line", "1", "--sku", "TUBE-48-3M", "--quantity", "10")[0] == 0
    code, out, _ = cli("hire", "quote", "1", as_json=True)
    quote = json.loads(out)
    assert quote["weeks"] == 2
    assert quote["hire_total_cents"] == 10 * 85 * 2

    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0
    code, out, _ = cli(
        "hire",
        "return",
        "1",
        "--sku",
        "TUBE-48-3M",
        "--returned",
        "9",
        "--damaged",
        "1",
        "--date",
        "2026-01-18",
        as_json=True,
    )
    assert code == 0
    result = json.loads(out)
    assert result["charges_cents"] == 1800
    assert result["hire_status"] == "off_hired"
    assert cli("hire", "close", "1")[0] == 0

    code, out, _ = cli("audit", "list", "--entity-type", "hire", as_json=True)
    actions = [row["action"] for row in json.loads(out)]
    assert "hire.return" in actions
    assert "hire.create" in actions


def test_exit_codes(cli) -> None:
    seed(cli)
    # 1: negative answer (not found, conflict, illegal state)
    code, _, err = cli("customer", "show", "999")
    assert code == 1
    assert "customer_not_found" in err
    # 2: unusable input
    code, _, err = cli(
        "component",
        "add",
        "--sku",
        "X-1",
        "--name",
        "X",
        "--category",
        "tube",
        "--weekly-rate",
        "1.005",
    )
    assert code == 2
    assert "money_fractional_cent" in err
    # 2: mutation without an actor
    code, _, err = cli("customer", "add", "--name", "No Actor", actor=None)
    assert code == 2
    assert "actor_required" in err


def test_json_error_shape(cli) -> None:
    seed(cli)
    code, _, err = cli("hire", "show", "42", as_json=True)
    assert code == 1
    payload = json.loads(err)
    assert payload["error"]["code"] == "hire_not_found"


def test_missing_database_is_exit_2(cli) -> None:
    code, _, err = cli("customer", "list")
    assert code == 2
    assert "database_missing" in err
