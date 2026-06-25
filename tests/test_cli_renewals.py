from __future__ import annotations

import json


def test_renewal_cli_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "policy",
        "create",
        "--kind",
        "plant",
        "--insurer",
        "Acme Mutual",
        "--policy-number",
        "PL-1",
        "--cover-limit",
        "10000.00",
        "--premium",
        "500.00",
        "--valid-from",
        "2026-01-01",
        "--valid-to",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0, out
    policy_id = json.loads(out)["id"]
    code, out, _ = cli(
        "renewal", "open", "--policy-id", str(policy_id), "--opened-on", "2026-11-01", as_json=True
    )
    assert code == 0, out
    case = json.loads(out)
    assert case["reference"] == "REN-000001"
    code, out, _ = cli(
        "renewal",
        "quote",
        str(case["id"]),
        "--insurer",
        "Beta Insurance",
        "--policy-number",
        "PL-2",
        "--cover-limit",
        "12000.00",
        "--premium",
        "550.00",
        "--valid-from",
        "2027-01-01",
        "--valid-to",
        "2027-12-31",
        as_json=True,
    )
    assert code == 0, out
    quote_id = json.loads(out)["id"]
    code, out, _ = cli("renewal", "compare", str(case["id"]), as_json=True)
    assert code == 0, out
    assert json.loads(out)["quotes"][0]["premium_delta_cents"] == 5_000
    # Same actor opened the case: segregated accept refuses.
    code, out, _ = cli(
        "renewal", "accept", str(case["id"]), "--quote-id", str(quote_id), as_json=True
    )
    assert code == 1
    code, out, _ = cli(
        "--actor",
        "jo",
        "renewal",
        "accept",
        str(case["id"]),
        "--quote-id",
        str(quote_id),
        as_json=True,
    )
    assert code == 0, out
    assert json.loads(out)["status"] == "accepted"
    code, out, _ = cli("report", "renewal-summary", as_json=True)
    assert code == 0, out
    assert json.loads(out)["premium_movement_cents"] == 5_000
    code, out, _ = cli("renewal", "list", "--status", "accepted")
    assert code == 0, out
    assert "REN-000001" in out
