"""CLI: credit commands, text and JSON, exit codes."""

from __future__ import annotations

import json


def test_cli_credit_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli("customer", "add", "--name", "Acme", as_json=True)
    assert code == 0
    customer_id = str(json.loads(out)["id"])
    code, out, _ = cli("credit", "score", customer_id, "--as-of", "2027-01-01", as_json=True)
    assert code == 0
    result = json.loads(out)
    assert result["score"] is None
    assert result["band"] == "insufficient_history"
    code, out, _ = cli("credit", "snapshot", customer_id, "--as-of", "2027-01-01", as_json=True)
    assert code == 0 and json.loads(out)["band"] == "insufficient_history"
    code, out, _ = cli("credit", "history", customer_id, as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("report", "credit-watchlist", "--as-of", "2027-01-01", as_json=True)
    assert code == 0 and json.loads(out) == []
    code, out, _ = cli("credit", "score", customer_id)
    assert code == 0 and "insufficient_history" in out
    assert cli("credit", "score", "999")[0] == 1


def test_cli_credit_snapshot_all_and_trend(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert cli("customer", "add", "--name", "Beta")[0] == 0
    code, out, _ = cli("credit", "snapshot-all", "--as-of", "2027-01-01", as_json=True)
    assert code == 0 and len(json.loads(out)) == 2
    code, out, _ = cli("credit", "trend", "1", as_json=True)
    assert code == 0 and json.loads(out)[0]["score_delta"] is None
    assert cli("credit", "apply-recommended", "1", "--as-of", "2027-01-01")[0] == 1
