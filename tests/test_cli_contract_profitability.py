"""Contract profitability CLI: text, JSON, exit codes."""

from __future__ import annotations

import json

from tests.conftest import CliRunner
from tests.test_cli_contracts import seed


def _contract(cli: CliRunner) -> None:
    seed(cli)
    assert (
        cli(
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
        )[0]
        == 0
    )
    assert cli("contract", "activate", "1")[0] == 0


def test_contract_profitability_cli(cli: CliRunner) -> None:
    _contract(cli)
    code, out, err = cli("contract", "profitability", "1", as_json=True)
    assert code == 0, err
    result = json.loads(out)
    assert result["reference"] == "FC-000001"
    assert result["hire_count"] == 0
    assert result["margin_bp"] is None
    code, out, err = cli("contract", "renewal", "1", "--as-of", "2026-12-01", as_json=True)
    assert code == 0, err
    renewal = json.loads(out)
    assert renewal["recommendation"] == "insufficient_data"
    assert renewal["days_to_expiry"] == 30
    code, out, err = cli("contract", "profitability-list", as_json=True)
    assert code == 0, err
    assert json.loads(out)["contract_count"] == 1
    code, out, err = cli(
        "contract", "cohorts", "--by", "start_year", "--as-of", "2026-06-01", as_json=True
    )
    assert code == 0, err
    assert json.loads(out)["cohorts"][0]["cohort"] == "2026"
    code, out, err = cli("report", "contract-profitability")
    assert code == 0, err
    assert "FC-000001" in out
    code, out, err = cli("report", "contract-cohorts", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, err
    assert json.loads(out)["cohort_by"] == "status"


def test_contract_profitability_cli_errors(cli: CliRunner) -> None:
    _contract(cli)
    code, _, err = cli("contract", "profitability", "999")
    assert code == 1
    assert "contract_not_found" in err
    code, _, err = cli(
        "contract", "profitability", "1", "--from", "2026-03-31", "--to", "2026-03-01"
    )
    assert code == 2
    code, _, err = cli("contract", "profitability-list", "--from", "2026-01-01")
    assert code == 2
    assert "period_incomplete" in err
