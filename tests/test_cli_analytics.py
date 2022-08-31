"""Analytics reports through the CLI, text and JSON."""

from __future__ import annotations

import json

import pytest
from tests.test_analytics_revenue import seed

from standfast.cli import main
from standfast.store import Database


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = tmp_path / "yard.db"
    database = Database(db_path)
    database.initialise()
    seed(database, "sam")

    def run(*argv: str, as_json: bool = False):
        args = ["--db", str(db_path), "--actor", "sam"]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


RANGE = ("--from", "2026-01-01", "--to", "2026-03-31")


@pytest.mark.parametrize(
    "command",
    [
        "revenue-monthly",
        "revenue-customers",
        "revenue-categories",
        "cash-collection",
        "utilisation-series",
        "fleet-utilisation",
        "crew-utilisation",
        "vehicle-utilisation",
        "profitability",
        "quote-funnel",
        "overdue-trends",
    ],
)
def test_range_reports_json(cli, command: str) -> None:
    code, out, err = cli("report", command, *RANGE, as_json=True)
    assert code == 0, err
    payload = json.loads(out)
    assert payload["date_from"] == "2026-01-01"


def test_revenue_monthly_text_and_values(cli) -> None:
    code, out, _ = cli("report", "revenue-monthly", *RANGE)
    assert code == 0
    assert "month month=2026-01" in out
    assert "revenue=44.00" in out
    code, out, _ = cli("report", "revenue-customers", *RANGE, "--limit", "1", as_json=True)
    customers = json.loads(out)["customers"]
    assert len(customers) == 1 and customers[0]["customer_name"] == "Beta"


def test_stock_value_and_bad_range(cli) -> None:
    code, out, _ = cli("report", "stock-value", as_json=True)
    assert code == 0
    assert json.loads(out)["owned_value_cents"] == 800000
    code, _, err = cli("report", "revenue-monthly", "--from", "2026-03-01", "--to", "2026-01-01")
    assert code == 2 and "date_range_invalid" in err
