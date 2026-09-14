"""CLI: handover certificate commands through the real entry point."""

from __future__ import annotations

import json


def seed(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "100",
        )[0]
        == 0
    )
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-12-01",
            "--expected-end",
            "2027-02-01",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-1", "--quantity", "5")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0
    assert (
        cli(
            "inspection",
            "record",
            "--hire-id",
            "1",
            "--date",
            "2026-12-02",
            "--result",
            "pass",
        )[0]
        == 0
    )


def test_handover_cli_round_trip(cli) -> None:  # type: ignore[no-untyped-def]
    seed(cli)
    code, out, _ = cli("handover", "draft", "--hire-id", "1", as_json=True)
    assert code == 0, out
    draft = json.loads(out)
    assert draft["reference"] == "HOV-000001"
    code, out, _ = cli(
        "handover",
        "issue",
        str(draft["id"]),
        "--issuer-name",
        "Sam Scaffolder",
        "--issuer-role",
        "supervisor",
        "--receiver-name",
        "Rita Client",
        "--receiver-role",
        "site_manager",
        "--issued-on",
        "2026-12-03",
        as_json=True,
    )
    assert code == 0, out
    issued = json.loads(out)
    assert issued["tag_kind"] == "green"
    assert issued["expires_on"] == "2026-12-09"
    code, out, _ = cli("handover", "live", "--hire-id", "1", "--as-of", "2026-12-05", as_json=True)
    assert code == 0 and json.loads(out)["live"]["reference"] == "HOV-000001"
    code, out, _ = cli("handover", "list", "--status", "issued", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli(
        "handover",
        "revoke",
        str(draft["id"]),
        "--reason",
        "structure altered",
        "--revoked-on",
        "2026-12-04",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["derived_status"] == "revoked"
    code, out, _ = cli("handover", "show", "999", as_json=True)
    assert code == 1


def test_handover_summary_report_cli(cli) -> None:  # type: ignore[no-untyped-def]
    seed(cli)
    code, out, _ = cli("report", "handover-summary", "--as-of", "2026-12-05", as_json=True)
    assert code == 0, out
    summary = json.loads(out)
    assert summary["on_hire_without_live"] == 1
    assert summary["live"] == 0
