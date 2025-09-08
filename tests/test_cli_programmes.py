"""Programme CLI: text, JSON and exit codes through the entry point."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_programme_cli_flow(cli: CliRunner) -> None:
    cli("init")
    code, out, _ = cli("customer", "add", "--name", "Acme", as_json=True)
    assert code == 0
    customer_id = json.loads(out)["id"]
    code, out, _ = cli(
        "programme",
        "create",
        "--customer-id",
        str(customer_id),
        "--title",
        "Rollout",
        "--starts-on",
        "2027-01-04",
        "--target-end-on",
        "2027-01-31",
        as_json=True,
    )
    assert code == 0
    programme = json.loads(out)
    assert programme["reference"] == "PRG-000001"
    code, out, _ = cli(
        "programme",
        "phase-add",
        str(programme["id"]),
        "--name",
        "Erect",
        "--planned-start-on",
        "2027-01-04",
        "--duration-days",
        "5",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["planned_end_on"] == "2027-01-08"
    code, out, _ = cli("programme", "critical-path", str(programme["id"]), as_json=True)
    assert code == 0
    assert json.loads(out)["earliest_finish_on"] == "2027-01-08"
    code, out, _ = cli("programme", "list")
    assert code == 0
    assert "PRG-000001" in out
    code, out, _ = cli("report", "programme-slippage", "--as-of", "2027-01-20", as_json=True)
    assert code == 0
    assert json.loads(out)["programmes"][0]["forecast_finish_on"] == "2027-01-24"


def test_programme_cli_errors(cli: CliRunner) -> None:
    cli("init")
    code, _out, err = cli("programme", "show", "99")
    assert code == 1
    assert "does not exist" in err
    code, _out, _err = cli(
        "programme",
        "create",
        "--customer-id",
        "99",
        "--title",
        "Ghost",
        "--starts-on",
        "2027-01-04",
        "--target-end-on",
        "2027-01-31",
    )
    assert code == 1
