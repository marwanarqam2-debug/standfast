from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, as_json: bool = False):
        args = ["--db", db_path, "--actor", "sam"]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    assert run("init")[0] == 0
    assert run("customer", "add", "--name", "Acme", "--email", "ops@acme.example")[0] == 0
    assert (
        run(
            "component",
            "add",
            "--sku",
            "BD-13",
            "--name",
            "Board",
            "--category",
            "board",
            "--stock",
            "20",
            "--weekly-rate",
            "1.20",
            "--replacement-cost",
            "9.00",
        )[0]
        == 0
    )
    return run


def test_customer_and_site_commands(cli) -> None:
    code, out, _ = cli("customer", "list", as_json=True)
    assert code == 0 and json.loads(out)[0]["name"] == "Acme"
    code, out, _ = cli("customer", "show", "1")
    assert code == 0 and "Acme" in out
    assert cli("site", "add", "--customer-id", "1", "--name", "North plot")[0] == 0
    code, out, _ = cli("site", "list", "--customer-id", "1", as_json=True)
    assert json.loads(out)[0]["name"] == "North plot"
    code, out, _ = cli("customer", "status", "1", "on_hold", as_json=True)
    assert json.loads(out)["status"] == "on_hold"
    assert cli("customer", "status", "1", "active")[0] == 0


def test_component_and_stock_commands(cli) -> None:
    code, out, _ = cli("component", "list", "--category", "board", as_json=True)
    assert json.loads(out)[0]["available"] == 20
    code, out, _ = cli("component", "show", "BD-13")
    assert "available=20" in out
    assert cli("component", "adjust", "BD-13", "--delta", "5", "--reason", "delivery")[0] == 0
    code, out, _ = cli("stock", "low", "--threshold", "30", as_json=True)
    assert json.loads(out)[0]["sku"] == "BD-13"
    code, _, err = cli("component", "repair", "BD-13", "--quantity", "1")
    assert code == 1 and "repair_exceeds_damaged" in err


def test_hire_listing_and_reports(cli) -> None:
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-01-12",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "BD-13", "--quantity", "5")[0] == 0
    code, out, _ = cli("hire", "show", "1")
    assert "line BD-13 x5" in out
    assert cli("hire", "remove-line", "1", "--sku", "BD-13")[0] == 0
    assert cli("hire", "add-line", "1", "--sku", "BD-13", "--quantity", "5")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0
    code, out, _ = cli("hire", "list", "--status", "on_hire", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("report", "overdue", "--as-of", "2026-01-20", as_json=True)
    assert json.loads(out)[0]["days_overdue"] == 8
    code, out, _ = cli("report", "summary", as_json=True)
    assert code == 0
    summary = json.loads(out)
    assert summary["units_on_hire"] == 5


def test_cancel_via_cli(cli) -> None:
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-01-12",
        )[0]
        == 0
    )
    code, out, _ = cli("hire", "cancel", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["status"] == "cancelled"
