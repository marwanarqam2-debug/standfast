"""Yard-audit CLI: text, JSON and exit codes through the entry point."""

from __future__ import annotations

import json


def test_yard_audit_cli_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _err = cli("yard", "add", "--name", "North yard", as_json=True)
    assert code == 0
    yard_id = json.loads(out)["id"]

    code, out, _err = cli(
        "yard-audit",
        "schedule",
        "--yard-id",
        str(yard_id),
        "--auditor",
        "pat",
        "--scheduled-on",
        "2026-03-02",
        as_json=True,
    )
    assert code == 0
    audit = json.loads(out)
    assert audit["reference"].startswith("YA-")
    assert audit["item_count"] == 10
    audit_id = str(audit["id"])

    assert cli("yard-audit", "start", audit_id, "--started-on", "2026-03-02")[0] == 0
    code, out, _err = cli("yard-audit", "show", audit_id, as_json=True)
    assert code == 0
    items = json.loads(out)["items"]
    for item in items:
        code, _out, _err = cli("yard-audit", "item-answer", str(item["id"]), "--outcome", "pass")
        assert code == 0
    code, out, _err = cli(
        "yard-audit", "complete", audit_id, "--completed-on", "2026-03-02", as_json=True
    )
    assert code == 0
    assert json.loads(out)["score_bp"] == 10000

    code, out, _err = cli("report", "yard-audit-trend", as_json=True)
    assert code == 0
    assert json.loads(out)["yards"][0]["average_score_bp"] == 10000


def test_yard_audit_cli_errors(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, _out, _err = cli("yard-audit", "show", "999")
    assert code == 1  # unknown record: negative answer
    code, _out, err = cli(
        "yard-audit",
        "schedule",
        "--yard-id",
        "999",
        "--auditor",
        "pat",
        "--scheduled-on",
        "2026-03-02",
    )
    assert code == 1
    assert "yard" in err
