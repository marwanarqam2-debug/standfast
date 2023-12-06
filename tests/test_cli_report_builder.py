"""Report-builder CLI through the real entry point."""

from __future__ import annotations

import json

from tests.conftest import CliRunner
from tests.test_cli_intake import seed_cli

SPEC = json.dumps(
    {
        "entity": "customers",
        "columns": ["name", "status"],
        "filters": [{"column": "status", "op": "eq", "value": "active"}],
    }
)


def test_report_builder_cli_flow(cli: CliRunner) -> None:
    seed_cli(cli)
    code, out, _ = cli("report-builder", "catalogue", as_json=True)
    assert code == 0
    assert any(row["entity"] == "customers" for row in json.loads(out))

    code, out, _ = cli(
        "report-builder",
        "create",
        "--name",
        "active customers",
        "--spec-json",
        SPEC,
        as_json=True,
    )
    assert code == 0
    created = json.loads(out)
    assert created["version"] == 1

    code, out, _ = cli("report-builder", "run", "1", "--format", "csv", as_json=True)
    assert code == 0
    result = json.loads(out)
    assert result["row_count"] == 1
    assert "Acme Scaffolding,active" in result["content"]

    code, out, _ = cli(
        "report-builder",
        "update",
        "1",
        "--spec-json",
        json.dumps({"entity": "customers", "columns": ["name"]}),
        as_json=True,
    )
    assert code == 0 and json.loads(out)["version"] == 2
    code, out, _ = cli("report-builder", "history", "1", as_json=True)
    assert [row["version"] for row in json.loads(out)] == [1, 2]

    code, _, _ = cli("report-builder", "archive", "1")
    assert code == 0
    code, _, err = cli("report-builder", "run", "1")
    assert code == 1 and "report_archived" in err
    code, _, _ = cli("report-builder", "restore", "1")
    assert code == 0


def test_report_builder_cli_refusals(cli: CliRunner) -> None:
    seed_cli(cli)
    code, _, err = cli(
        "report-builder",
        "create",
        "--name",
        "bad",
        "--spec-json",
        '{"entity": "audit_log", "columns": ["id"]}',
    )
    assert code == 2 and "report_entity_unknown" in err
    code, _, err = cli("report-builder", "create", "--name", "bad", "--spec-json", "{oops")
    assert code == 2 and "report_spec_json_invalid" in err
    code, _, err = cli("report-builder", "create", "--name", "bad")
    assert code == 2 and "report_spec_source" in err
