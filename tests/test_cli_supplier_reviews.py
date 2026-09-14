"""CLI: supplier scorecard and review commands."""

from __future__ import annotations

import json


def test_supplier_review_cli_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("supplier", "add", "--name", "TubeCo")[0] == 0
    code, out, _ = cli("supplier-review", "scorecard", "1", as_json=True)
    assert code == 0, out
    assert json.loads(out)["score_bp"] is None
    code, out, _ = cli(
        "supplier-review", "open", "--supplier-id", "1", "--opened-on", "2026-02-01", as_json=True
    )
    assert code == 0, out
    case = json.loads(out)
    assert case["reference"] == "SREV-000001"
    code, _, _ = cli(
        "supplier-review",
        "decide",
        str(case["id"]),
        "--decision",
        "approved",
        "--reason",
        "fine",
        as_json=True,
    )
    assert code == 1  # segregated: sam opened it
    code, out, _ = cli(
        "supplier-review",
        "decide",
        str(case["id"]),
        "--decision",
        "approved",
        "--reason",
        "fine",
        "--decided-on",
        "2026-02-02",
        actor="pat",
        as_json=True,
    )
    assert code == 0, out
    assert json.loads(out)["decision"] == "approved"
    code, out, _ = cli("report", "supplier-reviews", as_json=True)
    assert code == 0 and json.loads(out)["by_decision"]["approved"] == 1
    code, out, _ = cli("supplier-review", "ranking", as_json=True)
    assert code == 0 and json.loads(out)[0]["supplier_name"] == "TubeCo"
