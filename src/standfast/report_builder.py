"""Saved report definitions: allowlisted entities, typed filters.

A definition is data validated against the export registry -- the
same closed allowlist that governs data export. Entity and column
names can only ever come from that registry, filter operators from
a fixed set, and filter values are typed (text or whole numbers;
``in`` takes a bounded list). There is no way to express arbitrary
SQL, a join, or a column the registry does not publish.

Every edit is a new version with the full spec kept in history;
archiving retires a definition without erasing that history.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.export_registry import ENTITY_COLUMNS
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_text

FILTER_OPS = ("eq", "ne", "lt", "le", "gt", "ge", "contains", "in", "is_null", "not_null")
MAX_FILTERS = 20
MAX_IN_VALUES = 100


def report_catalogue() -> list[Row]:
    """Entities and columns a report definition may name."""
    return [
        {"entity": entity, "columns": list(columns)}
        for entity, (_, columns) in ENTITY_COLUMNS.items()
    ]


def _entity_columns(entity: Any) -> tuple[str, tuple[str, ...]]:
    if not isinstance(entity, str) or entity not in ENTITY_COLUMNS:
        raise ValidationError(
            f"unknown report entity {entity!r}; see the report catalogue",
            code="report_entity_unknown",
        )
    return entity, ENTITY_COLUMNS[entity][1]


def _column_list(value: Any, allowed: tuple[str, ...], *, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValidationError(f"{field} must be a non-empty list", code="report_columns_invalid")
    columns: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise ValidationError(
                f"{field} names a column outside the allowlist: {item!r}",
                code="report_column_unknown",
            )
        if item in columns:
            raise ValidationError(f"{field} repeats column {item!r}", code="report_column_repeat")
        columns.append(item)
    return columns


def _filter_value(op: str, value: Any) -> Any:
    if op in ("is_null", "not_null"):
        if value is not None:
            raise ValidationError(f"filter op {op} takes no value", code="report_filter_invalid")
        return None
    if op == "contains":
        if not isinstance(value, str) or not value:
            raise ValidationError(
                "contains filter needs non-empty text", code="report_filter_invalid"
            )
        return value
    if op == "in":
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_IN_VALUES:
            raise ValidationError(
                f"in filter needs 1-{MAX_IN_VALUES} values", code="report_filter_invalid"
            )
        types = {type(item) for item in value}
        if len(types) != 1 or types.pop() not in (str, int):
            raise ValidationError(
                "in filter values must be all text or all whole numbers",
                code="report_filter_invalid",
            )
        return value
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValidationError(
            "filter value must be text or a whole number", code="report_filter_invalid"
        )
    return value


def validate_spec(spec: Any) -> Row:
    """Validate and normalise a report spec; refuse anything outside."""
    if not isinstance(spec, dict):
        raise ValidationError("report spec must be an object", code="report_spec_invalid")
    known = {
        "entity",
        "columns",
        "filters",
        "group_by",
        "aggregate_columns",
        "sort_by",
        "sort_direction",
        "row_limit",
    }
    unknown = sorted(set(spec) - known)
    if unknown:
        raise ValidationError(
            f"report spec has unknown field(s): {', '.join(unknown)}",
            code="report_spec_invalid",
        )
    entity, allowed = _entity_columns(spec.get("entity"))
    columns = _column_list(spec.get("columns"), allowed, field="columns")
    raw_filters = spec.get("filters") or []
    if not isinstance(raw_filters, list) or len(raw_filters) > MAX_FILTERS:
        raise ValidationError(
            f"filters must be a list of at most {MAX_FILTERS}", code="report_filter_invalid"
        )
    filters: list[Row] = []
    for raw in raw_filters:
        if not isinstance(raw, dict) or set(raw) - {"column", "op", "value"}:
            raise ValidationError(
                "each filter is {column, op, value}", code="report_filter_invalid"
            )
        column = raw.get("column")
        if not isinstance(column, str) or column not in allowed:
            raise ValidationError(
                f"filter names a column outside the allowlist: {column!r}",
                code="report_column_unknown",
            )
        op = raw.get("op")
        if op not in FILTER_OPS:
            raise ValidationError(
                f"filter op must be one of {', '.join(FILTER_OPS)}: {op!r}",
                code="report_filter_invalid",
            )
        filters.append({"column": column, "op": op, "value": _filter_value(op, raw.get("value"))})
    group_by = spec.get("group_by")
    if group_by is not None and group_by not in allowed:
        raise ValidationError(
            f"group_by names a column outside the allowlist: {group_by!r}",
            code="report_column_unknown",
        )
    aggregates = spec.get("aggregate_columns") or []
    if aggregates:
        if group_by is None:
            raise ValidationError("aggregate_columns need a group_by", code="report_spec_invalid")
        aggregates = _column_list(aggregates, allowed, field="aggregate_columns")
    sort_by = spec.get("sort_by")
    if sort_by is not None:
        sortable = set(allowed)
        if group_by is not None:
            sortable = {group_by, "count", *(f"sum_{column}" for column in aggregates)}
        if sort_by not in sortable:
            raise ValidationError(
                f"sort_by is not sortable for this report: {sort_by!r}",
                code="report_sort_invalid",
            )
    direction = spec.get("sort_direction") or "asc"
    if direction not in ("asc", "desc"):
        raise ValidationError("sort_direction must be asc or desc", code="report_sort_invalid")
    row_limit = spec.get("row_limit", 1000)
    if isinstance(row_limit, bool) or not isinstance(row_limit, int) or not 1 <= row_limit <= 10000:
        raise ValidationError(
            "row_limit must be a whole number between 1 and 10000",
            code="report_limit_invalid",
        )
    return {
        "entity": entity,
        "columns": columns,
        "filters": filters,
        "group_by": group_by,
        "aggregate_columns": aggregates,
        "sort_by": sort_by,
        "sort_direction": direction,
        "row_limit": row_limit,
    }


def _definition_row(conn: sqlite3.Connection, definition_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM report_definitions WHERE id = ?", (definition_id,))
    if row is None:
        raise NotFoundError(
            f"report definition {definition_id} does not exist", code="report_not_found"
        )
    return _present(row)


def _present(row: Row) -> Row:
    presented = dict(row)
    presented["columns"] = json.loads(str(row.pop("columns_json")))
    presented["filters"] = json.loads(str(row.pop("filters_json")))
    presented["aggregate_columns"] = json.loads(str(row.pop("aggregate_columns_json")))
    return presented


def _spec_of(definition: Row) -> Row:
    return {
        key: definition[key]
        for key in (
            "entity",
            "columns",
            "filters",
            "group_by",
            "aggregate_columns",
            "sort_by",
            "sort_direction",
            "row_limit",
        )
    }


def _write_spec(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    definition_id: int,
    version: int,
    spec: Row,
) -> None:
    conn.execute(
        "UPDATE report_definitions SET entity = ?, columns_json = ?, filters_json = ?,"
        " group_by = ?, aggregate_columns_json = ?, sort_by = ?, sort_direction = ?,"
        " row_limit = ?, version = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (
            spec["entity"],
            json.dumps(spec["columns"]),
            json.dumps(spec["filters"]),
            spec["group_by"],
            json.dumps(spec["aggregate_columns"]),
            spec["sort_by"],
            spec["sort_direction"],
            spec["row_limit"],
            version,
            actor,
            db.now_iso(),
            definition_id,
        ),
    )
    conn.execute(
        "INSERT INTO report_definition_history"
        " (definition_id, version, spec_json, changed_by, changed_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (definition_id, version, json.dumps(spec, sort_keys=True), actor, db.now_iso()),
    )


def create_definition(db: Database, *, actor: str, name: str, spec: Any) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="report name", max_length=100)
    normalized = validate_spec(spec)
    with db.transaction() as conn:
        existing = fetch_one(
            conn,
            "SELECT id FROM report_definitions WHERE name = ? COLLATE NOCASE",
            (clean_name,),
        )
        if existing is not None:
            raise ConflictError(
                f"a report named {clean_name!r} already exists", code="report_name_exists"
            )
        cursor = conn.execute(
            "INSERT INTO report_definitions (name, entity, columns_json, created_by,"
            " created_at, updated_by, updated_at) VALUES (?, ?, '[]', ?, ?, ?, ?)",
            (clean_name, normalized["entity"], actor, db.now_iso(), actor, db.now_iso()),
        )
        definition_id = int(cursor.lastrowid or 0)
        _write_spec(conn, db, actor=actor, definition_id=definition_id, version=1, spec=normalized)
        db.audit(
            conn,
            actor=actor,
            action="report.create",
            entity_type="report_definition",
            entity_id=definition_id,
            detail={"name": clean_name, "entity": normalized["entity"]},
        )
        return _definition_row(conn, definition_id)


def get_definition(db: Database, definition_id: int) -> Row:
    with db.read() as conn:
        return _definition_row(conn, definition_id)


def get_definition_by_name(db: Database, name: str) -> Row:
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT id FROM report_definitions WHERE name = ? COLLATE NOCASE",
            (name.strip(),),
        )
        if row is None:
            raise NotFoundError(f"no report named {name!r}", code="report_not_found")
        return _definition_row(conn, int(row["id"]))


def list_definitions(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None and status not in ("active", "archived"):
        raise ValidationError("status must be active or archived", code="report_status_invalid")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM report_definitions WHERE (? IS NULL OR status = ?) ORDER BY name",
            (status, status),
        )
    return [_present(row) for row in rows]


def update_definition(db: Database, *, actor: str, definition_id: int, spec: Any) -> Row:
    """Replace the spec; version increments and history keeps every spec."""
    actor = require_actor(actor)
    normalized = validate_spec(spec)
    with db.transaction() as conn:
        current = _definition_row(conn, definition_id)
        version = int(current["version"]) + 1
        _write_spec(
            conn, db, actor=actor, definition_id=definition_id, version=version, spec=normalized
        )
        db.audit(
            conn,
            actor=actor,
            action="report.update",
            entity_type="report_definition",
            entity_id=definition_id,
            detail={"name": current["name"], "version": version},
        )
        return _definition_row(conn, definition_id)


def set_definition_status(db: Database, *, actor: str, definition_id: int, status: str) -> Row:
    actor = require_actor(actor)
    if status not in ("active", "archived"):
        raise ValidationError("status must be active or archived", code="report_status_invalid")
    with db.transaction() as conn:
        current = _definition_row(conn, definition_id)
        if current["status"] == status:
            raise ConflictError(
                f"report {current['name']!r} is already {status}",
                code="report_status_unchanged",
            )
        conn.execute(
            "UPDATE report_definitions SET status = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (status, actor, db.now_iso(), definition_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="report.archive" if status == "archived" else "report.restore",
            entity_type="report_definition",
            entity_id=definition_id,
            detail={"name": current["name"]},
        )
        return _definition_row(conn, definition_id)


def definition_history(db: Database, definition_id: int) -> list[Row]:
    with db.read() as conn:
        _definition_row(conn, definition_id)
        rows = fetch_all(
            conn,
            "SELECT version, spec_json, changed_by, changed_at"
            " FROM report_definition_history WHERE definition_id = ? ORDER BY version",
            (definition_id,),
        )
    return [
        {
            "version": row["version"],
            "spec": json.loads(str(row["spec_json"])),
            "changed_by": row["changed_by"],
            "changed_at": row["changed_at"],
        }
        for row in rows
    ]


def spec_of(definition: Row) -> Row:
    """The runnable spec of a presented definition."""
    return _spec_of(definition)
