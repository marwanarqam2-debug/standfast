"""CLI edges: renewal decisions, expiring list, health snapshot-all."""

from __future__ import annotations

import json


def _policy(cli) -> int:  # type: ignore[no-untyped-def]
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
    return int(json.loads(out)["id"])


def test_renewal_cli_decisions_and_expiring(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    policy_id = _policy(cli)
    code, out, _ = cli(
        "renewal", "expiring", "--as-of", "2026-12-01", "--within-days", "60", as_json=True
    )
    assert code == 0, out
    assert [row["id"] for row in json.loads(out)] == [policy_id]
    code, out, _ = cli(
        "renewal",
        "open",
        "--policy-id",
        str(policy_id),
        "--opened-on",
        "2026-12-01",
        as_json=True,
    )
    assert code == 0, out
    case_id = json.loads(out)["id"]
    # Lapse before expiry is unusable input (validation), not a crash.
    code, _, err = cli(
        "renewal",
        "lapse",
        str(case_id),
        "--reason",
        "no cover",
        "--decided-on",
        "2026-12-15",
    )
    assert code == 2, err
    code, out, _ = cli(
        "renewal",
        "decline",
        str(case_id),
        "--reason",
        "risk retired",
        "--decided-on",
        "2026-12-15",
        as_json=True,
    )
    assert code == 0, out
    assert json.loads(out)["status"] == "declined"
    code, out, _ = cli("report", "renewal-summary", "--as-of", "2027-01-15", as_json=True)
    assert code == 0, out
    summary = json.loads(out)
    assert summary["cases"]["declined"] == 1
    assert summary["premium_movement_cents"] is None


def test_health_cli_snapshot_all_and_watchlist(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli("customer", "add", "--name", "Watch Co", as_json=True)
    assert code == 0, out
    customer_id = json.loads(out)["id"]
    code, out, _ = cli("customer-health", "snapshot-all", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, out
    assert json.loads(out)["created"] == 1
    code, out, _ = cli("customer-health", "snapshot-all", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, out
    assert json.loads(out)["skipped_existing"] == 1
    code, out, _ = cli("customer-health", "trend", str(customer_id), as_json=True)
    assert code == 0, out
    assert len(json.loads(out)) == 1
    code, out, _ = cli("report", "health-watchlist", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, out
    assert [row["customer_id"] for row in json.loads(out)] == [customer_id]
