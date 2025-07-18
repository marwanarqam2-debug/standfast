"""Quality-audit CLI: text, JSON and exit codes."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_quality_audit_cli_flow(cli: CliRunner) -> None:
    code, out, _ = cli("init")
    assert code == 0
    code, out, _ = cli(
        "quality-audit",
        "schedule",
        "--title",
        "Goods-in checks",
        "--scope-kind",
        "process",
        "--process-name",
        "goods-in",
        "--auditor",
        "sam",
        "--scheduled-on",
        "2026-12-28",
        "--due-on",
        "2026-12-30",
        actor="jo",
        as_json=True,
    )
    assert code == 0
    audit = json.loads(out)
    assert audit["reference"] == "QA-000001" and audit["status"] == "scheduled"

    code, out, _ = cli("quality-audit", "start", "1", "--started-on", "2026-12-28", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "in_progress"

    code, out, _ = cli(
        "quality-audit",
        "finding-add",
        "1",
        "--category",
        "storage",
        "--severity",
        "major",
        "--description",
        "tubes on walkway",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["reference"] == "QF-000001"

    code, out, _ = cli("quality-audit", "list")
    assert code == 0 and "QA-000001" in out

    code, out, _ = cli("report", "quality-audits", "--as-of", "2026-12-29", as_json=True)
    assert code == 0
    summary = json.loads(out)
    assert summary["findings_by_severity"]["major"] == 1

    code, out, _ = cli(
        "report",
        "quality-audit-trend",
        "--from",
        "2026-12-01",
        "--to",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["finding_count"] == 1


def test_quality_audit_cli_errors(cli: CliRunner) -> None:
    cli("init")
    # scope without its link is a typed validation error, exit 2
    code, _out, err = cli(
        "quality-audit",
        "schedule",
        "--title",
        "x",
        "--scope-kind",
        "yard",
        "--auditor",
        "sam",
        "--scheduled-on",
        "2026-12-28",
        "--due-on",
        "2026-12-30",
    )
    assert code == 2 and "quality_audit_scope_required" in err
    code, _out, err = cli("quality-audit", "show", "99")
    assert code == 1 and "quality_audit_not_found" in err
