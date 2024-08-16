"""Running saved reports: filters, grouping, rendering, truncation."""

from __future__ import annotations
import sys

from pathlib import Path

import pytest

from standfast.catalogue import create_customer
from standfast.errors import StateError, ValidationError
from standfast.report_builder import create_definition, set_definition_status
from standfast.report_run import run_definition
from standfast.store import Database


def seed_customers(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="Acme 50% Ltd", credit_limit_cents=1000)
    create_customer(db, actor=actor, name="Beta", credit_limit_cents=2000)
    create_customer(db, actor=actor, name="=Formula Co", credit_limit_cents=3000)


def test_run_filters_sort_and_renderings(db: Database, actor: str) -> None:
    seed_customers(db, actor)
    definition = create_definition(
        db,
        actor=actor,
        name="big customers",
        spec={
            "entity": "customers",
            "columns": ["name", "credit_limit_cents"],
            "filters": [{"column": "credit_limit_cents", "op": "ge", "value": 2000}],
            "sort_by": "credit_limit_cents",
            "sort_direction": "desc",
        },
    )
    result = run_definition(db, actor=actor, definition_id=int(definition["id"]))
    assert [row["name"] for row in result["rows"]] == ["=Formula Co", "Beta"]
    assert "Beta" in result["content"] and "Acme" not in result["content"]
    csv_result = run_definition(db, actor=actor, definition_id=int(definition["id"]), format="csv")
    assert "'=Formula Co,3000" in csv_result["content"]  # formula-guarded
    json_result = run_definition(
        db, actor=actor, definition_id=int(definition["id"]), format="json"
    )
    assert '"Beta"' in json_result["content"]


def test_contains_escapes_like_wildcards(db: Database, actor: str) -> None:
    seed_customers(db, actor)
    definition = create_definition(
        db,
        actor=actor,
        name="percent",
        spec={
            "entity": "customers",
            "columns": ["name"],
            "filters": [{"column": "name", "op": "contains", "value": "50%"}],
        },
    )
    result = run_definition(db, actor=actor, definition_id=int(definition["id"]))
    assert [row["name"] for row in result["rows"]] == ["Acme 50% Ltd"]


def test_grouping_with_aggregates(db: Database, actor: str) -> None:
    seed_customers(db, actor)
    definition = create_definition(
        db,
        actor=actor,
        name="by status",
        spec={
            "entity": "customers",
            "columns": ["status"],
            "group_by": "status",
            "aggregate_columns": ["credit_limit_cents"],
            "sort_by": "count",
            "sort_direction": "desc",
        },
    )
    result = run_definition(db, actor=actor, definition_id=int(definition["id"]))
    assert result["rows"] == [{"status": "active", "count": 3, "sum_credit_limit_cents": 6000}]
    assert result["columns"] == ["status", "count", "sum_credit_limit_cents"]


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_truncation_reported_and_output_file_written(
    db: Database, actor: str, tmp_path: Path
) -> None:
    seed_customers(db, actor)
    definition = create_definition(
        db,
        actor=actor,
        name="one only",
        spec={"entity": "customers", "columns": ["name"], "row_limit": 1},
    )
    output = tmp_path / "report.csv"
    result = run_definition(
        db,
        actor=actor,
        definition_id=int(definition["id"]),
        format="csv",
        output_path=output,
    )
    assert result["row_count"] == 1 and result["truncated"] is True
    assert output.read_text(encoding="utf-8").startswith("name\n")
    assert result["output"]["bytes"] > 0


def test_archived_refuses_and_bad_format_refused(db: Database, actor: str) -> None:
    seed_customers(db, actor)
    definition = create_definition(
        db, actor=actor, name="x", spec={"entity": "customers", "columns": ["name"]}
    )
    with pytest.raises(ValidationError):
        run_definition(db, actor=actor, definition_id=int(definition["id"]), format="xml")
    set_definition_status(db, actor=actor, definition_id=int(definition["id"]), status="archived")
    with pytest.raises(StateError):
        run_definition(db, actor=actor, definition_id=int(definition["id"]))
