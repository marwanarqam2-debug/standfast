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
            "1.00",
            "--replacement-cost",
            "10.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2025-12-01",
        "--expected-end",
        "2026-03-30",
        as_json=True,
    )
    assert code == 0
    hire_id = str(json.loads(out)["id"])
    assert cli("hire", "add-line", hire_id, "--sku", "TUBE-1", "--quantity", "20")[0] == 0
    assert cli("hire", "reserve", hire_id)[0] == 0


def test_cli_forecast_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "forecast", "history", "TUBE-1", "--as-of", "2026-03-02", "--weeks", "4", as_json=True
    )
    assert code == 0
    assert [row["units_out"] for row in json.loads(out)["weeks"]] == [20, 20, 20, 20]
    code, out, _ = cli(
        "forecast",
        "component",
        "TUBE-1",
        "--as-of",
        "2026-03-02",
        "--history-weeks",
        "8",
        "--horizon-weeks",
        "2",
    )
    assert code == 0
    assert "forecast_units=20.0000" in out
    code, out, _ = cli(
        "forecast",
        "backtest",
        "TUBE-1",
        "--as-of",
        "2026-03-02",
        "--holdout-weeks",
        "4",
        "--history-weeks",
        "12",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["mape_basis_points"] == 0
    code, out, _ = cli(
        "report",
        "stock-out-risk",
        "--as-of",
        "2026-03-02",
        "--history-weeks",
        "8",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)[0]["risk"] == "none"
    code, out, _ = cli(
        "report",
        "purchase-recommendations",
        "--as-of",
        "2026-03-02",
        "--history-weeks",
        "8",
    )
    assert code == 0
    assert "(none)" in out


def test_cli_forecast_errors(cli) -> None:
    seed(cli)
    code, _, err = cli("forecast", "component", "NOPE-1", "--as-of", "2026-03-02")
    assert code == 1
    assert "component_not_found" in err
    code, _, err = cli(
        "forecast", "component", "TUBE-1", "--as-of", "2026-03-02", "--history-weeks", "2"
    )
    assert code == 2
    assert "forecast_history_short" in err
