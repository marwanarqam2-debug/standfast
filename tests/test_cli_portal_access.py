"""CLI: portal grants, checks, log and grant-bound generation."""

from __future__ import annotations

import json


def test_portal_grant_cli_round_trip(cli) -> None:
    code, out, _ = cli("init")
    assert code == 0
    code, out, _ = cli("customer", "add", "--name", "Acme", as_json=True)
    assert code == 0, out
    customer_id = json.loads(out)["id"]
    code, out, err = cli(
        "portal",
        "grant-add",
        "--customer-id",
        str(customer_id),
        "--contact-name",
        "Jo",
        "--contact-email",
        "jo@acme.example",
        "--sections",
        "hires,invoices",
        "--valid-from",
        "2027-01-01",
        "--valid-to",
        "2027-03-31",
        as_json=True,
    )
    assert code == 0, err
    grant = json.loads(out)
    assert grant["state"] == "active" and grant["section_list"] == ["hires", "invoices"]
    code, out, _ = cli("portal", "grant-list", "--as-of", "2027-02-01", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli(
        "portal",
        "grant-check",
        str(grant["id"]),
        "--sections",
        "balance",
        "--as-of",
        "2027-02-01",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["allowed"] is False
    code, out, _ = cli(
        "portal",
        "add",
        "--customer-id",
        str(customer_id),
        "--name",
        "Monthly",
        "--sections",
        "hires,balance",
        "--cadence",
        "monthly",
        "--first-due-on",
        "2027-01-31",
        as_json=True,
    )
    assert code == 0, out
    pack_id = json.loads(out)["id"]
    code, out, err = cli(
        "portal",
        "generate",
        str(pack_id),
        "--generated-on",
        "2027-01-31",
        "--grant-id",
        str(grant["id"]),
        as_json=True,
    )
    assert code == 0, err
    result = json.loads(out)
    assert result["effective_sections"] == ["hires"]
    assert result["withheld_sections"] == ["balance"]
    code, out, _ = cli("portal", "access-log", "--outcome", "denied", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("portal", "access-summary", "--as-of", "2027-02-01", as_json=True)
    summary = json.loads(out)
    assert summary["generations"] == 1 and summary["denied"] == 1
    code, out, _ = cli(
        "portal",
        "grant-revoke",
        str(grant["id"]),
        "--reason",
        "left",
        "--revoked-on",
        "2027-02-02",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["state"] == "revoked"
    code, _, err = cli(
        "portal",
        "generate",
        str(pack_id),
        "--generated-on",
        "2027-02-28",
        "--grant-id",
        str(grant["id"]),
    )
    assert code == 2 and "revoked" in err
