"""Running saved reports: bound parameters, three renderings.

Identifiers in the generated SQL come only from the validated
spec -- which came only from the export registry allowlist -- and
every filter value is a bound parameter. ``contains`` is a LIKE
with the wildcards in the value escaped, so searching for ``50%``
finds the literal text. The row limit fetches one extra row so
truncation is reported, never silent.

Running a report is audited like an export: who ran what, which
version, how many rows. Archived definitions refuse to run.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from standfast.data_export import guard_formula_cell
from standfast.errors import StateError, ValidationError
from standfast.export_registry import ENTITY_COLUMNS
from standfast.files import write_private_file
from standfast.report_builder import get_definition, spec_of, validate_spec
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor

REPORT_FORMATS = ("text", "csv", "json")
_OPS_SQL = {"eq": "=", "ne": "!=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}


def _where(spec: Row) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for item in spec["filters"]:
        column, op, value = item["column"], item["op"], item["value"]
        if op in _OPS_SQL:
            clauses.append(f"{column} {_OPS_SQL[op]} ?")
            params.append(value)
        elif op == "contains":
            escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append(f"{column} LIKE ? ESCAPE '\\'")
            params.append(f"%{escaped}%")
        elif op == "in":
            clauses.append(f"{column} IN ({', '.join('?' for _ in value)})")
            params.extend(value)
        elif op == "is_null":
            clauses.append(f"{column} IS NULL")
        else:  # not_null, the only remaining validated op
            clauses.append(f"{column} IS NOT NULL")
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _query(spec: Row) -> tuple[str, list[Any], list[str]]:
    table = ENTITY_COLUMNS[spec["entity"]][0]
    where, params = _where(spec)
    if spec["group_by"] is not None:
        group = spec["group_by"]
        aggregates = spec["aggregate_columns"]
        select = [group, "COUNT(*) AS count"]
        select += [f"COALESCE(SUM({column}), 0) AS sum_{column}" for column in aggregates]
        output_columns = [group, "count", *(f"sum_{column}" for column in aggregates)]
        sql = f"SELECT {', '.join(select)} FROM {table}{where} GROUP BY {group}"  # noqa: S608 - allowlisted identifiers
        default_sort = group
    else:
        output_columns = list(spec["columns"])
        sql = f"SELECT {', '.join(output_columns)} FROM {table}{where}"  # noqa: S608 - allowlisted identifiers
        default_sort = output_columns[0]
    sort_by = spec["sort_by"] or default_sort
    direction = "DESC" if spec["sort_direction"] == "desc" else "ASC"
    sql += f" ORDER BY {sort_by} {direction} LIMIT ?"
    params.append(int(spec["row_limit"]) + 1)
    return sql, params, output_columns


def render_text(columns: list[str], rows: list[Row]) -> str:
    """Aligned plain-text table; long cells truncated with a marker."""

    def cell(value: Any) -> str:
        text = "" if value is None else str(value)
        return text if len(text) <= 40 else text[:39] + "…"

    widths = [
        max(len(column), *(len(cell(row.get(column))) for row in rows)) if rows else len(column)
        for column in columns
    ]
    lines = [
        "  ".join(column.ljust(width) for column, width in zip(columns, widths, strict=True)),
        "  ".join("-" * width for width in widths),
    ]
    for row in rows:
        lines.append(
            "  ".join(
                cell(row.get(column)).ljust(width)
                for column, width in zip(columns, widths, strict=True)
            ).rstrip()
        )
    return "\n".join(lines) + "\n"


def render_csv(columns: list[str], rows: list[Row]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(
            [
                "" if row.get(column) is None else guard_formula_cell(row[column])
                for column in columns
            ]
        )
    return buffer.getvalue()


def run_definition(
    db: Database,
    *,
    actor: str,
    definition_id: int,
    format: str = "text",
    output_path: str | Path | None = None,
    overwrite: bool = False,
) -> Row:
    """Run a saved report; optionally write the rendering to a file."""
    actor = require_actor(actor)
    cleaned = format.strip().lower()
    if cleaned not in REPORT_FORMATS:
        raise ValidationError(
            f"report format must be one of {', '.join(REPORT_FORMATS)}: {format!r}",
            code="report_format_invalid",
        )
    definition = get_definition(db, definition_id)
    if definition["status"] != "active":
        raise StateError(
            f"report {definition['name']!r} is archived; restore it before running",
            code="report_archived",
        )
    # Re-validate the stored spec: a hand-edited row must not widen
    # the allowlist at run time.
    spec = validate_spec(spec_of(definition))
    sql, params, columns = _query(spec)
    with db.transaction() as conn:
        try:
            rows = fetch_all(conn, sql, params)
        except sqlite3.Error as exc:
            raise ValidationError(
                f"report {definition['name']!r} could not run: {exc}",
                code="report_run_failed",
            ) from exc
        truncated = len(rows) > int(spec["row_limit"])
        rows = rows[: int(spec["row_limit"])]
        db.audit(
            conn,
            actor=actor,
            action="report.run",
            entity_type="report_definition",
            entity_id=definition_id,
            detail={
                "name": definition["name"],
                "version": definition["version"],
                "format": cleaned,
                "row_count": len(rows),
                "truncated": truncated,
            },
        )
    if cleaned == "csv":
        content = render_csv(columns, rows)
    elif cleaned == "json":
        content = json.dumps(rows, indent=2, sort_keys=True) + "\n"
    else:
        content = render_text(columns, rows)
    result: Row = {
        "definition_id": definition_id,
        "name": definition["name"],
        "version": definition["version"],
        "entity": spec["entity"],
        "format": cleaned,
        "columns": columns,
        "row_count": len(rows),
        "truncated": truncated,
        "rows": rows,
        "content": content,
    }
    if output_path is not None:
        written = write_private_file(output_path, content, overwrite=overwrite)
        result["output"] = written
    return result
