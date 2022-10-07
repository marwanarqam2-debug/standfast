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
from standfast.files import write_private_file
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor

EXPORT_FORMAT = "standfast-export"
EXPORT_FORMAT_VERSION = 1

# entity -> (table, columns in export order). Identifiers come only
# from this fixed registry, never from input, so interpolating them
# into SQL is safe; values are never interpolated at all.
_ENTITY_COLUMNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "customers": (
        "customers",
        (
            "id",
            "name",
            "contact_name",
            "email",
            "phone",
            "address",
            "credit_limit_cents",
            "status",
            "payment_terms_days",
            "pricing_tier",
            "discount_basis_points",
            "price_list_id",
            "contact_channel",
            "notifications_opt_out",
            "created_at",
        ),
    ),
    "sites": (
        "sites",
        ("id", "customer_id", "name", "address", "access_notes", "created_at"),
    ),
    "components": (
        "components",
        (
            "id",
            "sku",
            "name",
            "category",
            "description",
            "stock_total",
            "stock_damaged",
            "stock_lost",
            "weekly_hire_rate_cents",
            "replacement_cost_cents",
            "weight_grams",
            "volume_litres",
            "status",
            "reorder_point",
            "created_at",
        ),
    ),
    "hires": (
        "hires",
        (
            "id",
            "reference",
            "customer_id",
            "site_id",
            "status",
            "start_date",
            "expected_end_date",
            "actual_end_date",
            "deposit_cents",
            "notes",
            "created_by",
            "created_at",
        ),
    ),
    "hire_lines": (
        "hire_lines",
        (
            "id",
            "hire_id",
            "component_id",
            "sku",
            "quantity",
            "weekly_rate_cents",
            "returned_quantity",
            "damaged_quantity",
            "lost_quantity",
        ),
    ),
    "invoices": (
        "invoices",
        (
            "id",
            "reference",
            "customer_id",
            "hire_id",
            "status",
            "issued_on",
            "due_on",
            "payment_terms_days",
            "tax_rate_basis_points",
            "subtotal_cents",
            "tax_cents",
            "deposit_applied_cents",
            "total_cents",
            "notes",
            "void_reason",
            "voided_on",
            "created_by",
            "created_at",
        ),
    ),
    "invoice_lines": (
        "invoice_lines",
        (
            "id",
            "invoice_id",
            "hire_line_id",
            "kind",
            "description",
            "quantity",
            "weeks",
            "unit_price_cents",
            "amount_cents",
            "created_at",
        ),
    ),
    "quotes": (
        "quotes",
        (
            "id",
            "reference",
            "customer_id",
            "site_id",
            "status",
            "valid_until",
            "hire_start_date",
            "hire_end_date",
            "hire_weeks",
            "deposit_cents",
            "tax_rate_basis_points",
            "subtotal_cents",
            "tax_cents",
            "total_cents",
            "design_json",
            "notes",
            "sent_on",
            "accepted_on",
            "rejected_on",
            "expired_on",
            "converted_on",
            "converted_hire_id",
            "created_by",
            "created_at",
        ),
    ),
    "quote_lines": (
        "quote_lines",
        (
            "id",
            "quote_id",
            "component_id",
            "kind",
            "sku",
            "description",
            "quantity",
            "weeks",
            "weekly_rate_cents",
            "amount_cents",
            "created_at",
        ),
    ),
    "crews": ("crews", ("id", "name", "status", "notes", "created_at")),
    "crew_members": (
        "crew_members",
        ("id", "crew_id", "name", "role", "phone", "active", "created_at"),
    ),
    "vehicles": (
        "vehicles",
        (
            "id",
            "registration",
            "kind",
            "capacity_kg",
            "status",
            "notes",
            "created_at",
            "payload_kg",
            "volume_litres",
            "odometer_km",
        ),
    ),
    "price_lists": (
        "price_lists",
        ("id", "name", "status", "valid_from", "valid_to", "notes", "created_by", "created_at"),
    ),
    "price_list_items": (
        "price_list_items",
        ("id", "price_list_id", "component_id", "weekly_rate_cents", "updated_by", "updated_at"),
    ),
    "duration_discounts": (
        "duration_discounts",
        ("id", "min_weeks", "discount_basis_points", "label", "created_by", "created_at"),
    ),
    "notification_templates": (
        "notification_templates",
        (
            "id",
            "code",
            "channel",
            "subject",
            "body",
            "status",
            "created_by",
            "created_at",
            "updated_at",
        ),
    ),
    "notifications": (
        "notifications",
        (
            "id",
            "template_code",
            "channel",
            "customer_id",
            "recipient",
            "subject",
            "body",
            "variables_json",
            "status",
            "dedupe_key",
            "entity_type",
            "entity_id",
            "due_on",
            "created_by",
            "created_at",
            "rendered_at",
            "sent_at",
            "sent_by",
            "cancel_reason",
        ),
    ),
    "suppliers": (
        "suppliers",
        (
            "id",
            "name",
            "contact_name",
            "email",
            "phone",
            "address",
            "payment_terms_days",
            "status",
            "notes",
            "created_at",
        ),
    ),
}

EXPORT_ENTITIES: tuple[str, ...] = tuple(_ENTITY_COLUMNS)

# Parent entity -> (child entity, foreign key on the child, JSON key).
_NESTED: dict[str, tuple[str, str, str]] = {
    "hires": ("hire_lines", "hire_id", "lines"),
    "invoices": ("invoice_lines", "invoice_id", "lines"),
    "quotes": ("quote_lines", "quote_id", "lines"),
    "crews": ("crew_members", "crew_id", "members"),
    "price_lists": ("price_list_items", "price_list_id", "items"),
}

TOP_LEVEL_ENTITIES: tuple[str, ...] = tuple(
    entity
    for entity in EXPORT_ENTITIES
    if entity not in {child for child, _, _ in _NESTED.values()}
)


def export_columns(entity: str) -> tuple[str, ...]:
    """The stable column order for one export entity."""
    if entity not in _ENTITY_COLUMNS:
        raise ValidationError(
            f"unknown export entity {entity!r}; expected one of {', '.join(EXPORT_ENTITIES)}",
            code="export_entity_unknown",
        )
    return _ENTITY_COLUMNS[entity][1]


def _entity_rows(conn: sqlite3.Connection, entity: str) -> list[Row]:
    table, columns = _ENTITY_COLUMNS[entity]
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
    return fetch_all(conn, f"SELECT {column_list} FROM {table} ORDER BY id")  # noqa: S608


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
        entities: dict[str, list[Row]] = {}
        for entity in TOP_LEVEL_ENTITIES:
            parents = rows[entity]
            nested = _NESTED.get(entity)
            if nested is not None:
                child_entity, foreign_key, key = nested
                children: dict[int, list[Row]] = {}
                for child in rows[child_entity]:
                    children.setdefault(int(child[foreign_key]), []).append(child)
                for parent in parents:
                    parent[key] = children.get(int(parent["id"]), [])
            entities[entity] = parents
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


def render_csv(entity: str, rows: list[Row]) -> str:
    """One entity as CSV text: stable header, deterministic rows.

    Standard CSV quoting handles commas, quotes and newlines; ``None``
    becomes an empty cell. Formula-looking text is guarded by
    :func:`guard_formula_cell`.
    """
    columns = export_columns(entity)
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
