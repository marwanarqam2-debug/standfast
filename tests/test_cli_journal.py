"""Journal CLI: install, manual, derive, reports, text and JSON."""

from __future__ import annotations

import json


def test_journal_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli("journal", "accounts-install", as_json=True)
    assert code == 0
    assert len(json.loads(out)["installed"]) == 16
    code, out, _ = cli(
        "journal",
        "manual",
        "--entry-date",
        "2026-01-15",
        "--memo",
        "Opening",
        "--line",
        "1000:debit:50000",
        "--line",
        "4000:credit:50000",
        as_json=True,
    )
    assert code == 0
    entry = json.loads(out)
    assert entry["total_cents"] == 50000
    code, out, _ = cli("journal", "derive", as_json=True)
    assert code == 0 and json.loads(out)["posted_total"] == 0
    code, out, _ = cli("report", "trial-balance", "--as-of", "2026-01-31", as_json=True)
    assert code == 0
    balance = json.loads(out)
    assert balance["balanced"] is True
    code, out, _ = cli("journal", "periods", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["period_month"] == "2026-01"
    code, out, _ = cli("journal", "accounts-list")
    assert code == 0 and "1000" in out


def test_journal_cli_errors(cli) -> None:
    assert cli("init")[0] == 0
    # Derive before installing the chart: typed refusal, exit 1.
    code, _, err = cli("journal", "derive")
    assert code == 1
    assert "install the standard chart" in err
    cli("journal", "accounts-install")
    code, _, err = cli(
        "journal",
        "manual",
        "--entry-date",
        "2026-01-15",
        "--memo",
        "Wrong",
        "--line",
        "1000:debit:100",
        "--line",
        "4000:credit:99",
    )
    assert code == 2
    assert "does not balance" in err
