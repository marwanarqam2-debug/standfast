"""CLI: dispute commands through the real entry point."""

from __future__ import annotations

import json


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--email", "a@example.com")[0] == 0
    assert cli("invoice", "create", "--customer-id", "1")[0] == 0
    assert (
        cli(
            "invoice",
            "add-line",
            "1",
            "--description",
            "Hire",
            "--quantity",
            "1",
            "--unit-price",
            "1000.00",
        )[0]
        == 0
    )
    assert cli("invoice", "issue", "1", "--date", "2026-12-01")[0] == 0


def test_dispute_cli_round_trip(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "dispute",
        "open",
        "--invoice-id",
        "1",
        "--amount-cents",
        "40000",
        "--reason",
        "query",
        "--opened-on",
        "2026-12-02",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["reference"] == "DSP-000001"
    code, out, _ = cli(
        "dispute",
        "evidence",
        "1",
        "--kind",
        "note",
        "--body",
        "photo received",
        as_json=True,
    )
    assert code == 0
    code, out, _ = cli("dispute", "ageing", "--as-of", "2026-12-20", as_json=True)
    assert code == 0 and json.loads(out)["open_amount_cents"] == 40000
    # opener (default actor) cannot resolve; a second actor can
    code, _out, _err = cli("dispute", "resolve-credit", "1", "--resolved-on", "2026-12-05")
    assert code == 1
    code, out, err = cli(
        "dispute",
        "resolve-credit",
        "1",
        "--resolved-on",
        "2026-12-05",
        actor="pat",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["status"] == "resolved_credit"
