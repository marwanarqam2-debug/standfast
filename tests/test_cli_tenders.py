"""CLI: tender commands, text and JSON, exit codes."""

from __future__ import annotations

import json


def test_cli_tender_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    code, out, _ = cli(
        "tender",
        "create",
        "--customer-id",
        "1",
        "--title",
        "Tower A scaffold",
        "--deadline",
        "2026-05-01",
        "--estimated-value",
        "10000.00",
        "--win-probability-bp",
        "4000",
        as_json=True,
    )
    assert code == 0
    tender = json.loads(out)
    assert tender["reference"] == "TEN-000001"
    assert tender["weighted_value_cents"] == 400_000
    tender_id = str(tender["id"])
    code, out, _ = cli("tender", "checklist-defaults", tender_id, as_json=True)
    assert code == 0 and json.loads(out)["installed"] == 6
    code, out, _ = cli(
        "tender",
        "checklist-score",
        tender_id,
        "--criterion",
        "expected margin",
        "--score",
        "5",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["score"] == 5
    code, out, _ = cli("tender", "show", tender_id, as_json=True)
    assert code == 0
    assert json.loads(out)["assessment"]["complete"] is False
    code, out, _ = cli(
        "tender",
        "convert",
        tender_id,
        "--valid-until",
        "2026-05-15",
        "--hire-start",
        "2026-06-01",
        "--hire-end",
        "2026-06-15",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["quote"]["reference"].startswith("Q-")
    assert cli("tender", "submit", tender_id, "--submitted-on", "2026-04-20")[0] == 0
    # Lost without a reason is unusable input.
    code, _, _ = cli(
        "tender", "decide", tender_id, "--outcome", "lost", "--decided-on", "2026-05-10"
    )
    assert code == 2
    code, out, _ = cli(
        "tender",
        "decide",
        tender_id,
        "--outcome",
        "won",
        "--decided-on",
        "2026-05-10",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "won"
    code, out, _ = cli("report", "tender-win-loss", as_json=True)
    assert code == 0 and json.loads(out)["win_rate_bp"] == 10000
    code, out, _ = cli("report", "tender-pipeline", "--as-of", "2026-04-01", as_json=True)
    assert code == 0 and json.loads(out)["open_count"] == 0
    code, out, _ = cli("tender", "list")
    assert code == 0 and "TEN-000001" in out
    code, _, _ = cli("tender", "show", "999")
    assert code == 1
