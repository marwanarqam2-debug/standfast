"""CLI: tag commands, text and JSON, exit codes."""

from __future__ import annotations

import json


def test_cli_tag_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "HOIST-1",
            "--name",
            "Hoist",
            "--category",
            "access",
            "--stock",
            "2",
            "--weekly-rate",
            "5.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "tag",
        "register",
        "--code",
        "TAG-001",
        "--sku",
        "HOIST-1",
        "--serial",
        "SN-1",
        as_json=True,
    )
    assert code == 0
    unit = json.loads(out)
    assert unit["status"] == "in_yard"
    unit_id = str(unit["id"])
    code, out, _ = cli("tag", "scan", unit_id, "damage", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "damaged"
    code, out, _ = cli("tag", "scan", unit_id, "in", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "in_yard"
    code, out, _ = cli("tag", "show", unit_id, as_json=True)
    assert code == 0
    events = [event["event"] for event in json.loads(out)["scan_events"]]
    assert events == ["register", "damage", "in"]
    code, out, _ = cli("report", "tagged-summary", as_json=True)
    assert code == 0 and json.loads(out)["reconciles"] is True
    code, out, _ = cli("report", "tagged-missing", "--as-of", "2027-01-01", as_json=True)
    assert code == 0 and json.loads(out) == []
    code, out, _ = cli("tag", "list")
    assert code == 0 and "TAG-001" in out
    assert cli("tag", "show", "999")[0] == 1
    assert cli("tag", "scan", unit_id, "found")[0] == 1


def test_cli_tag_range_and_labels(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "HOIST-1",
            "--name",
            "Hoist",
            "--category",
            "access",
            "--stock",
            "5",
            "--weekly-rate",
            "5.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "tag",
        "register-range",
        "--code-prefix",
        "TAG-",
        "--count",
        "3",
        "--sku",
        "HOIST-1",
        as_json=True,
    )
    assert code == 0
    assert [unit["code"] for unit in json.loads(out)] == ["TAG-001", "TAG-002", "TAG-003"]
    code, out, _ = cli("report", "tagged-labels", as_json=True)
    assert code == 0 and len(json.loads(out)) == 3
    assert (
        cli("tag", "register-range", "--code-prefix", "TAG-", "--count", "3", "--sku", "HOIST-1")[0]
        == 1
    )
