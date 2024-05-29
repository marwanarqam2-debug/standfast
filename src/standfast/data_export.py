"""Export of the core records as JSON or CSV.

An export is a complete, deterministic snapshot of the entities an
operator would need to move to another system or hand to an accountant:
customers, sites, components, hires with their lines, invoices and
quotes with their lines, crews with their members, vehicles and
suppliers. Rows are ordered by id, columns are in a fixed registry
order, and nothing is paginated or truncated -- an export that silently
dropped rows would be worse than no export at all.

Exports contain customer contact details and pricing, so they are
treated as sensitive: the actor is required and every export is
written to the audit trail, and files written by
:func:`write_export_file` are ``0600``. CSV cells that a spreadsheet
would read as a formula (leading ``=``, ``+``, ``-`` or ``@``) are
guarded with a leading apostrophe; see docs/data.md.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from standfast.errors import ValidationError
from standfast.export_registry import ENTITY_COLUMNS, EXPORT_ENTITIES, NESTED, TOP_LEVEL_ENTITIES
from standfast.files import write_private_file
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor

EXPORT_FORMAT = "standfast-export"
EXPORT_FORMAT_VERSION = 1

__all__ = [
    "ENTITY_COLUMNS",
    "EXPORT_ENTITIES",
    "EXPORT_FORMAT",
    "EXPORT_FORMAT_VERSION",
    "NESTED",
    "TOP_LEVEL_ENTITIES",
    "export_columns",
    "export_csv",
    "export_entity_catalogue",
    "export_json",
    "guard_formula_cell",
    "render_csv",
    "render_json",
    "render_rows_csv",
    "write_export_file",
]


def export_columns(entity: str) -> tuple[str, ...]:
    """The stable column order for one export entity."""
    if entity not in ENTITY_COLUMNS:
        raise ValidationError(
            f"unknown export entity {entity!r}; expected one of {', '.join(EXPORT_ENTITIES)}",
            code="export_entity_unknown",
        )
    return ENTITY_COLUMNS[entity][1]


def _entity_rows(conn: sqlite3.Connection, entity: str) -> list[Row]:
    table, columns = ENTITY_COLUMNS[entity]
    if entity == "hire_lines":
        # The SKU travels with the line so a CSV of hire lines is
        # readable without joining back to the catalogue by hand.
        return fetch_all(
            conn,
            "SELECT hl.id, hl.hire_id, hl.component_id, c.sku, hl.quantity,"
            " hl.weekly_rate_cents, hl.returned_quantity, hl.damaged_quantity,"
            " hl.lost_quantity FROM hire_lines hl"
            " JOIN components c ON c.id = hl.component_id ORDER BY hl.id",
        )
    column_list = ", ".join(columns)
    # Join tables (toolbox attendees) have no id; order by their key
    # columns so exports stay deterministic for every entity.
    order = "id" if "id" in columns else ", ".join(columns)
    return fetch_all(conn, f"SELECT {column_list} FROM {table} ORDER BY {order}")  # noqa: S608


def _schema_version(conn: sqlite3.Connection) -> int:
    row = fetch_one(conn, "SELECT MAX(version) AS v FROM schema_migrations")
    return int(row["v"]) if row is not None and row["v"] is not None else 0


def export_json(db: Database, *, actor: str) -> Row:
    """The whole core dataset as one JSON-ready envelope.

    The envelope names the export format and its version, the database
    schema version it was taken from, when it was exported, and a row
    count per entity (children included) so a consumer can check the
    payload is complete before trusting it. Child rows (hire, invoice
    and quote lines, crew members) nest under their parents.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        rows = {entity: _entity_rows(conn, entity) for entity in EXPORT_ENTITIES}
        counts = {entity: len(entity_rows) for entity, entity_rows in rows.items()}
        # Attach children to parents at every level, so chains nest
        # fully (intake batch -> orders -> lines), then publish only
        # the top-level entities.
        for entity, (child_entity, foreign_key, key) in NESTED.items():
            children: dict[int, list[Row]] = {}
            for child in rows[child_entity]:
                children.setdefault(int(child[foreign_key]), []).append(child)
            for parent in rows[entity]:
                parent[key] = children.get(int(parent["id"]), [])
        entities = {entity: rows[entity] for entity in TOP_LEVEL_ENTITIES}
        envelope: Row = {
            "format": EXPORT_FORMAT,
            "format_version": EXPORT_FORMAT_VERSION,
            "schema_version": _schema_version(conn),
            "exported_at": db.now_iso(),
            "counts": counts,
            "entities": entities,
        }
        db.audit(
            conn,
            actor=actor,
            action="data.export_json",
            entity_type="export",
            entity_id=None,
            detail={"counts": counts, "schema_version": envelope["schema_version"]},
        )
        return envelope


def render_json(envelope: Row) -> str:
    """The export envelope as deterministic JSON text."""
    return json.dumps(envelope, indent=2, sort_keys=True) + "\n"


_FORMULA_LEADERS = ("=", "+", "-", "@")


def guard_formula_cell(value: Any) -> Any:
    """Neutralise a text cell a spreadsheet would execute as a formula.

    A leading apostrophe forces text interpretation in Excel and
    Sheets. Leading whitespace is checked too, because some
    spreadsheets trim before deciding. Numbers pass through untouched:
    a negative amount is data, not a formula. Standfast's own importer
    removes exactly this guard, so an exported file re-imports to the
    original value.
    """
    if not isinstance(value, str):
        return value
    stripped = value.lstrip(" \t\r\n")
    if stripped[:1] in _FORMULA_LEADERS:
        return "'" + value
    return value


def render_rows_csv(columns: list[str] | tuple[str, ...], rows: list[Row]) -> str:
    """Rows as CSV text under ``columns``: stable header, guarded cells.

    The one CSV shape Standfast writes -- entity export, asset
    register, payroll and journal exports all render through here,
    so formula guarding and ``None`` handling cannot drift apart.
    Standard CSV quoting handles commas, quotes and newlines.
    """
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


def render_csv(entity: str, rows: list[Row]) -> str:
    """One export entity as CSV text (see :func:`render_rows_csv`)."""
    return render_rows_csv(export_columns(entity), rows)


def export_csv(db: Database, *, actor: str, entity: str) -> Row:
    """One entity as CSV text, with its row count, audited."""
    actor = require_actor(actor)
    export_columns(entity)  # refuse an unknown entity before opening the database
    with db.transaction() as conn:
        rows = _entity_rows(conn, entity)
        content = render_csv(entity, rows)
        db.audit(
            conn,
            actor=actor,
            action="data.export_csv",
            entity_type="export",
            entity_id=None,
            detail={"entity": entity, "row_count": len(rows)},
        )
        return {"entity": entity, "row_count": len(rows), "content": content}


def write_export_file(path: str | Path, content: str, *, overwrite: bool = False) -> Row:
    """Write export text atomically ``0600``; see :mod:`standfast.files`."""
    return write_private_file(
        path,
        content,
        overwrite=overwrite,
        exists_code="export_file_exists",
        prefix=".standfast-export-",
    )


def export_entity_catalogue() -> list[Row]:
    """The exportable entities and their columns, for discovery.

    Metadata only -- no data, no actor, no audit. Child entities
    (lines, members) nest under their parents in JSON and export as
    their own CSV; the three importable entities are marked.
    """
    from standfast.import_fields import IMPORT_ENTITIES

    return [
        {
            "entity": entity,
            "columns": list(export_columns(entity)),
            "top_level": entity in TOP_LEVEL_ENTITIES,
            "importable": entity in IMPORT_ENTITIES,
        }
        for entity in EXPORT_ENTITIES
    ]
