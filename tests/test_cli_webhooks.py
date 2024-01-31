"""Webhook CLI through the real entry point (no network: dispatch
with an unset secret refuses before sending)."""

from __future__ import annotations

import json

from tests.conftest import CliRunner
from tests.test_cli_intake import seed_cli


def test_webhook_cli_flow(cli: CliRunner) -> None:
    seed_cli(cli)
    code, out, _ = cli("webhook", "event-types", as_json=True)
    assert code == 0
    assert {"event_type": "hire.created"} in json.loads(out)

    code, out, _ = cli(
        "webhook",
        "subscribe",
        "--name",
        "ops",
        "--url",
        "https://example.invalid/hook",
        "--event",
        "hire.created",
        "--event",
        "invoice.issued",
        "--secret-ref",
        "STANDFAST_HOOK_SECRET",
        as_json=True,
    )
    assert code == 0
    subscription = json.loads(out)
    assert subscription["event_types"] == ["hire.created", "invoice.issued"]
    sub_id = subscription["id"]

    code, out, _ = cli("webhook", "subscriptions", as_json=True)
    assert code == 0 and json.loads(out)[0]["name"] == "ops"

    code, out, _ = cli("webhook", "test", str(sub_id), as_json=True)
    assert code == 0 and json.loads(out)["event_type"] == "webhook.test"
    event_id = json.loads(out)["id"]

    code, out, _ = cli("webhook", "sync", as_json=True)
    assert code == 0 and json.loads(out)["queued"] == 0

    code, out, _ = cli("webhook", "events", "--status", "queued", as_json=True)
    assert code == 0 and [e["id"] for e in json.loads(out)] == [event_id]

    code, out, _ = cli("webhook", "event", str(event_id), as_json=True)
    assert code == 0 and json.loads(out)["attempts_detail"] == []

    code, _, err = cli("webhook", "dispatch")
    assert code == 2 and "webhook_secret_missing" in err

    code, out, _ = cli("webhook", "pause", str(sub_id), as_json=True)
    assert code == 0 and json.loads(out)["status"] == "paused"
    code, out, _ = cli("webhook", "resume", str(sub_id), as_json=True)
    assert code == 0 and json.loads(out)["status"] == "active"

    code, out, _ = cli("webhook", "update", str(sub_id), "--max-attempts", "3", as_json=True)
    assert code == 0 and json.loads(out)["max_attempts"] == 3

    code, out, _ = cli("webhook", "cancel", str(event_id), "--reason", "test done", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "cancelled"


def test_webhook_cli_errors(cli: CliRunner) -> None:
    seed_cli(cli)
    code, _, err = cli(
        "webhook",
        "subscribe",
        "--name",
        "x",
        "--url",
        "https://example.invalid",
        "--event",
        "hire.exploded",
        "--secret-ref",
        "HOOK_SECRET",
    )
    assert code == 2 and "webhook_event_type_unknown" in err
    code, _, err = cli("webhook", "subscription", "999")
    assert code == 1 and "webhook_subscription_not_found" in err
    code, _, err = cli("webhook", "retry", "999")
    assert code == 1 and "webhook_event_not_found" in err
