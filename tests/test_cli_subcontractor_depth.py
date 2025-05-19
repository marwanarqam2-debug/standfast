"""CLI: subcontractor rates, capacity, defects, scorecard."""

from __future__ import annotations

import json


def test_subcontractor_depth_cli(cli) -> None:
    assert cli("init")[0] == 0
    code, out, err = cli(
        "subcontractor",
        "create",
        "--name",
        "Acme Scaffolds",
        "--trade",
        "erect",
        "--insurance-expires",
        "2027-12-31",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli(
        "subcontractor",
        "rate-add",
        "--subcontractor-id",
        "1",
        "--rate-kind",
        "day",
        "--description",
        "two-person crew",
        "--rate",
        "450.00",
        "--valid-from",
        "2026-01-01",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["rate_cents"] == 45_000
    code, out, _ = cli(
        "subcontractor",
        "rate-lookup",
        "--subcontractor-id",
        "1",
        "--rate-kind",
        "day",
        "--on-date",
        "2026-12-28",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["found"] is True
    code, out, _ = cli(
        "subcontractor",
        "capacity-set",
        "--subcontractor-id",
        "1",
        "--capacity-date",
        "2026-12-28",
        "--crews-available",
        "2",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["crews_available"] == 2
    code, out, _ = cli(
        "subcontractor",
        "capacity",
        "--date-from",
        "2026-12-28",
        "--date-to",
        "2026-12-28",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["calendar"][0]["headroom_crews"] == 2
    code, out, _ = cli("subcontractor", "scorecard", "1", as_json=True)
    assert code == 0 and json.loads(out)["score"] is None
    code, out, _ = cli("subcontractor", "preferred", as_json=True)
    assert code == 0 and len(json.loads(out)["unscored"]) == 1
    code, out, _ = cli("subcontractor", "rates", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("subcontractor", "defects", as_json=True)
    assert code == 0 and json.loads(out) == []
