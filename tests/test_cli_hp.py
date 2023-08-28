"""Hire-purchase through the real CLI: text, JSON, exit codes."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def seed_cli(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    code, _, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48",
        "--name",
        "Steel tube",
        "--category",
        "tube",
        "--stock",
        "100",
        "--replacement-cost",
        "18.00",
    )
    assert code == 0, err


def test_hp_cli_flow(cli: CliRunner) -> None:
    seed_cli(cli)
    code, out, err = cli(
        "hire-purchase",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-01-15",
        "--term-months",
        "12",
        "--deposit",
        "100.00",
        "--rate-bp",
        "1200",
        "--line",
        "TUBE-48:50",
        as_json=True,
    )
    assert code == 0, err
    agreement = json.loads(out)
    assert agreement["reference"] == "HP-000001"
    assert agreement["cash_price_cents"] == 90_000
    code, _, err = cli(
        "hire-purchase",
        "pay",
        "1",
        "--kind",
        "deposit",
        "--amount",
        "100.00",
        "--on",
        "2026-01-15",
    )
    assert code == 0, err
    code, out, err = cli("hire-purchase", "activate", "1", "--on", "2026-01-15", as_json=True)
    assert code == 0, err
    assert json.loads(out)["status"] == "active"
    code, out, err = cli(
        "hire-purchase", "settlement-quote", "1", "--as-of", "2026-01-20", as_json=True
    )
    assert code == 0, err
    assert json.loads(out)["settlement_cents"] == 80_000
    code, out, err = cli("report", "hp-portfolio", "--as-of", "2026-01-20", as_json=True)
    assert code == 0, err
    assert json.loads(out)["live_agreements"] == 1
    code, out, _ = cli("hire-purchase", "show", "1")
    assert code == 0 and "HP-000001" in out


def test_hp_cli_errors(cli: CliRunner) -> None:
    seed_cli(cli)
    code, _, err = cli(
        "hire-purchase",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-01-15",
        "--term-months",
        "12",
        "--line",
        "bogus",
    )
    assert code == 2 and "hp_line_invalid" in err
    code, _, _ = cli("hire-purchase", "show", "99")
    assert code == 1
