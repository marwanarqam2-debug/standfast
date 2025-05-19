"""CLI: disposal lots through the real entry point."""

from __future__ import annotations

import json


def test_disposal_cli_round_trip(cli) -> None:
    assert cli("init")[0] == 0
    code, out, err = cli(
        "asset",
        "create",
        "--kind",
        "equipment",
        "--name",
        "Forklift",
        "--acquired",
        "2026-01-15",
        "--cost",
        "1000.00",
        "--life-months",
        "12",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli(
        "disposal", "create", "--title", "Surplus forklift", "--reserve", "800.00", as_json=True
    )
    assert code == 0, err
    assert json.loads(out)["reference"] == "LOT-000001"
    code, _out, err = cli("disposal", "add-asset", "1", "--asset-id", "1", as_json=True)
    assert code == 0, err
    code, _out, err = cli(
        "disposal",
        "open",
        "1",
        "--opens-on",
        "2026-12-20",
        "--closes-on",
        "2026-12-27",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli(
        "disposal",
        "bid",
        "1",
        "--bidder-name",
        "Buyer",
        "--amount",
        "1100.00",
        "--bid-on",
        "2026-12-21",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["reserve_met"] is True
    # creator cannot award
    code, _out, _err = cli("disposal", "award", "1", "--awarded-on", "2026-12-27")
    assert code == 1
    code, out, err = cli(
        "disposal", "award", "1", "--awarded-on", "2026-12-27", actor="pat", as_json=True
    )
    assert code == 0, err
    payload = json.loads(out)
    assert payload["gain_loss_cents"] == 10_000
    code, out, err = cli(
        "disposal",
        "settle",
        "1",
        "--settled-on",
        "2026-12-29",
        "--payment-reference",
        "BANK-1",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["status"] == "settled"
    code, out, _ = cli("disposal", "report", "--year", "2026", as_json=True)
    assert code == 0 and json.loads(out)["proceeds_cents"] == 110_000
    code, out, _ = cli("disposal", "show", "1")
    assert code == 0 and "LOT-000001" in out
