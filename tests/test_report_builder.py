"""Report definition validation and versioned CRUD."""

from __future__ import annotations

import pytest

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.report_builder import (
    create_definition,
    definition_history,
    get_definition_by_name,
    list_definitions,
    report_catalogue,
    set_definition_status,
    update_definition,
    validate_spec,
)
from standfast.store import Database

SPEC = {
    "entity": "hires",
    "columns": ["reference", "status", "start_date"],
    "filters": [{"column": "status", "op": "in", "value": ["reserved", "on_hire"]}],
    "sort_by": "start_date",
    "sort_direction": "desc",
    "row_limit": 50,
}


def test_catalogue_comes_from_export_registry() -> None:
    catalogue = {row["entity"]: row["columns"] for row in report_catalogue()}
    assert "hires" in catalogue and "status" in catalogue["hires"]
    assert "audit_log" not in catalogue


def test_validate_spec_normalises_defaults() -> None:
    spec = validate_spec({"entity": "customers", "columns": ["name"]})
    assert spec["filters"] == [] and spec["group_by"] is None
    assert spec["sort_direction"] == "asc" and spec["row_limit"] == 1000


@pytest.mark.parametrize(
    "spec",
    [
        {"entity": "audit_log", "columns": ["id"]},
        {"entity": "hires", "columns": ["password"]},
        {"entity": "hires", "columns": []},
        {"entity": "hires", "columns": ["id", "id"]},
        {"entity": "hires", "columns": ["id"], "surprise": 1},
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "regex", "value": "x"}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "secret", "op": "eq", "value": 1}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "eq", "value": 1.5}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "eq", "value": True}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "in", "value": [1, "x"]}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "is_null", "value": 1}],
        },
        {
            "entity": "hires",
            "columns": ["id"],
            "filters": [{"column": "reference", "op": "contains", "value": ""}],
        },
        {"entity": "hires", "columns": ["id"], "aggregate_columns": ["deposit_cents"]},
        {"entity": "hires", "columns": ["id"], "group_by": "status", "sort_by": "start_date"},
        {"entity": "hires", "columns": ["id"], "sort_direction": "sideways"},
        {"entity": "hires", "columns": ["id"], "row_limit": 0},
        {"entity": "hires", "columns": ["id"], "row_limit": 10001},
        "not an object",
    ],
)
def test_validate_spec_refusals(spec: object) -> None:
    with pytest.raises(ValidationError):
        validate_spec(spec)


def test_create_update_history_archive(db: Database, actor: str) -> None:
    created = create_definition(db, actor=actor, name="Monday hires", spec=SPEC)
    assert created["version"] == 1 and created["status"] == "active"
    assert created["columns"] == SPEC["columns"]
    with pytest.raises(ConflictError):
        create_definition(db, actor=actor, name="monday HIRES", spec=SPEC)
    updated = update_definition(
        db,
        actor=actor,
        definition_id=int(created["id"]),
        spec={**SPEC, "row_limit": 10},
    )
    assert updated["version"] == 2 and updated["row_limit"] == 10
    history = definition_history(db, int(created["id"]))
    assert [row["version"] for row in history] == [1, 2]
    assert history[0]["spec"]["row_limit"] == 50
    assert history[1]["spec"]["row_limit"] == 10
    archived = set_definition_status(
        db, actor=actor, definition_id=int(created["id"]), status="archived"
    )
    assert archived["status"] == "archived"
    assert list_definitions(db, status="active") == []
    assert get_definition_by_name(db, "MONDAY hires")["id"] == created["id"]
    with pytest.raises(NotFoundError):
        get_definition_by_name(db, "nope")
