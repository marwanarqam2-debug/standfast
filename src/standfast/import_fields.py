"""Import field specifications and file parsing.

Import is deliberately narrow: customers, components and suppliers --
the reference data a yard would bring from a spreadsheet or another
system. Hires, invoices and quotes are history with interlocking
state, and are exported for reading but never imported; a backup is
the way to move a whole database (see docs/data.md).

Every field an import file may carry is named here. Unknown fields are
refused, never ignored, because a misspelled column silently dropping
data is exactly the failure import exists to avoid. The two metadata
fields an export carries, ``id`` and ``created_at``, are recognised
and ignored: the target database assigns its own ids and stamps its
own creation times. Money fields are integer cents, as exported --
``credit_limit_cents: 50000`` means 500.00, with no decimal guessing.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

from standfast.catalogue import CUSTOMER_STATUSES
from standfast.components import CATEGORIES, COMPONENT_STATUSES
from standfast.errors import ValidationError
from standfast.suppliers import SUPPLIER_STATUSES

IMPORT_ENTITIES = ("customers", "components", "suppliers")
DUPLICATE_MODES = ("refuse", "skip", "update")
MAX_IMPORT_ROWS = 100_000
MAX_IMPORT_BYTES = 50_000_000

_INT_PATTERN = re.compile(r"^-?\d+$")
# price_list_id is exported for reference but not imported: price
# lists themselves are not importable, so an assignment cannot travel.
_METADATA_FIELDS = ("id", "created_at", "price_list_id")


@dataclass(frozen=True)
class Field:
    name: str
    kind: str  # "text", "int" or "choice"
    required: bool = False
    default: Any = None
    choices: tuple[str, ...] = ()


FIELD_SPECS: dict[str, tuple[Field, ...]] = {
    "customers": (
        Field("name", "text", required=True),
        Field("contact_name", "text"),
        Field("email", "text"),
        Field("phone", "text"),
        Field("address", "text"),
        Field("credit_limit_cents", "int", default=0),
        Field("status", "choice", default="active", choices=CUSTOMER_STATUSES),
        Field("payment_terms_days", "int", default=30),
        Field("pricing_tier", "choice", choices=("standard", "trade", "contract", "partner")),
        Field("discount_basis_points", "int", default=0),
        Field("contact_channel", "choice", default="email", choices=("email", "sms", "letter")),
        Field("notifications_opt_out", "int", default=0),
    ),
    "components": (
        Field("sku", "text", required=True),
        Field("name", "text", required=True),
        Field("category", "choice", required=True, choices=CATEGORIES),
        Field("description", "text"),
        Field("stock_total", "int", default=0),
        Field("stock_damaged", "int", default=0),
        Field("stock_lost", "int", default=0),
        Field("stock_quarantined", "int", default=0),
        Field("weekly_hire_rate_cents", "int", default=0),
        Field("replacement_cost_cents", "int", default=0),
        Field("weight_grams", "int", default=0),
        Field("volume_litres", "int", default=0),
        Field("status", "choice", default="active", choices=COMPONENT_STATUSES),
        Field("reorder_point", "int", default=0),
        Field("expected_life_years", "int", default=0),
    ),
    "suppliers": (
        Field("name", "text", required=True),
        Field("contact_name", "text"),
        Field("email", "text"),
        Field("phone", "text"),
        Field("address", "text"),
        Field("payment_terms_days", "int", default=30),
        Field("status", "choice", default="active", choices=SUPPLIER_STATUSES),
        Field("notes", "text"),
    ),
}

# The field that identifies an existing record for duplicate handling.
IDENTITY_FIELD = {"customers": "name", "components": "sku", "suppliers": "name"}


def require_import_entity(entity: str) -> str:
    if entity not in IMPORT_ENTITIES:
        raise ValidationError(
            f"cannot import {entity!r}; importable entities are {', '.join(IMPORT_ENTITIES)}",
            code="import_entity_unknown",
        )
    return entity


def require_duplicate_mode(mode: str) -> str:
    if mode not in DUPLICATE_MODES:
        raise ValidationError(
            f"duplicate mode must be one of {', '.join(DUPLICATE_MODES)}: {mode!r}",
            code="import_duplicate_mode_invalid",
        )
    return mode


def _known_fields(entity: str) -> set[str]:
    return {field.name for field in FIELD_SPECS[entity]} | set(_METADATA_FIELDS)


def parse_import_text(entity: str, text: str, *, format: str) -> list[tuple[int, dict[str, Any]]]:
    """Parse CSV or JSON import text into ``(row_number, raw_row)`` pairs.

    Row numbers are the ones a person sees in their editor: for CSV
    the physical line (header is row 1, first record row 2); for JSON
    the 1-based position in the array. File-level problems -- malformed
    JSON, a missing or unknown CSV column, an export envelope for the
    wrong entity -- raise immediately; row-level problems are reported
    per row by the import engine.
    """
    require_import_entity(entity)
    if len(text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValidationError(
            f"import file exceeds {MAX_IMPORT_BYTES} bytes", code="import_file_too_large"
        )
    if format == "csv":
        rows = _parse_csv(entity, text)
    elif format == "json":
        rows = _parse_json(entity, text)
    else:
        raise ValidationError(
            f"import format must be csv or json: {format!r}", code="import_format_invalid"
        )
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationError(
            f"import file has {len(rows)} rows; the limit is {MAX_IMPORT_ROWS}",
            code="import_too_many_rows",
        )
    return rows


def _parse_csv(entity: str, text: str) -> list[tuple[int, dict[str, Any]]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None:
        raise ValidationError("CSV import has no header row", code="import_header_missing")
    headers = [header.strip() for header in reader.fieldnames]
    if any(not header for header in headers) or len(set(headers)) != len(headers):
        raise ValidationError(
            f"CSV header has blank or duplicate columns: {reader.fieldnames}",
            code="import_header_invalid",
        )
    unknown = [header for header in headers if header not in _known_fields(entity)]
    if unknown:
        raise ValidationError(
            f"unknown {entity} field(s) in CSV header: {', '.join(unknown)}",
            code="import_unknown_field",
        )
    identity = IDENTITY_FIELD[entity]
    if identity not in headers:
        raise ValidationError(
            f"CSV header must include the identity field {identity!r}",
            code="import_identity_missing",
        )
    rows: list[tuple[int, dict[str, Any]]] = []
    for raw in reader:
        if None in raw:
            raise ValidationError(
                f"CSV row {reader.line_num} has more values than the header",
                code="import_row_malformed",
            )
        values = {
            header: raw[original]
            for header, original in zip(headers, reader.fieldnames, strict=True)
        }
        if all(value is None or value.strip() == "" for value in values.values()):
            continue  # a blank line carries no record; its number still counts
        rows.append((reader.line_num, values))
    return rows


def _parse_json(entity: str, text: str) -> list[tuple[int, dict[str, Any]]]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"import file is not valid JSON: {exc}", code="import_json_invalid"
        ) from exc
    records: Any
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict) and isinstance(payload.get("entities"), dict):
        if payload.get("format") not in (None, "standfast-export"):
            raise ValidationError(
                f"unrecognised export format {payload.get('format')!r}",
                code="import_format_unknown",
            )
        version = payload.get("format_version", 1)
        if not isinstance(version, int) or version > 1:
            raise ValidationError(
                f"export format version {version!r} is newer than this Standfast reads",
                code="import_format_too_new",
            )
        if entity not in payload["entities"]:
            raise ValidationError(
                f"export envelope has no {entity!r} entity", code="import_entity_missing"
            )
        records = payload["entities"][entity]
    elif isinstance(payload, dict) and entity in payload:
        records = payload[entity]
    else:
        raise ValidationError(
            "JSON import must be an array of records, an export envelope, "
            f"or an object with a {entity!r} array",
            code="import_json_shape",
        )
    if not isinstance(records, list):
        raise ValidationError(f"{entity} records must be a JSON array", code="import_json_shape")
    rows: list[tuple[int, dict[str, Any]]] = []
    for index, record in enumerate(records, start=1):
        if isinstance(record, dict):
            rows.append((index, record))
        else:
            rows.append((index, {"__row_error__": "record is not a JSON object"}))
    return rows


def _unguard_formula(value: str) -> str:
    """Remove the exporter's spreadsheet-formula guard, exactly once."""
    if value.startswith("'") and value[1:].lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
        return value[1:]
    return value


def coerce_row(entity: str, raw: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validate and coerce one raw row against the field spec.

    Returns ``(values, errors)``: values holds only fields present in
    the row (metadata excluded), errors holds one typed entry per
    problem field so a dry run can report every issue in a row at
    once. Required-field checks for creation happen in the engine,
    which knows whether the row creates or updates.
    """
    if "__row_error__" in raw:
        return {}, [{"code": "import_row_malformed", "message": str(raw["__row_error__"])}]
    specs = {field.name: field for field in FIELD_SPECS[entity]}
    errors: list[dict[str, Any]] = []
    for key in raw:
        if key not in specs and key not in _METADATA_FIELDS:
            errors.append(
                {
                    "code": "import_unknown_field",
                    "field": key,
                    "message": f"unknown {entity} field {key!r}",
                }
            )
    values: dict[str, Any] = {}
    for name, field in specs.items():
        if name not in raw:
            continue
        value = raw[name]
        coerced, error = _coerce_value(field, value)
        if error is not None:
            errors.append(error)
        elif coerced is not _ABSENT:
            values[name] = coerced
    identity = IDENTITY_FIELD[entity]
    if identity not in values and not any(error.get("field") == identity for error in errors):
        errors.append(
            {
                "code": "import_identity_missing",
                "field": identity,
                "message": f"{identity} is required to identify the record",
            }
        )
    return values, errors


class _Absent:
    pass


_ABSENT = _Absent()


def _coerce_value(field: Field, value: Any) -> tuple[Any, dict[str, Any] | None]:
    def error(code: str, message: str) -> tuple[Any, dict[str, Any]]:
        return None, {"code": code, "field": field.name, "message": message}

    if value is None:
        if field.required:
            return error("import_field_blank", f"{field.name} must not be blank")
        return None, None
    if field.kind == "int":
        if isinstance(value, (bool, float)):
            return error("import_field_type", f"{field.name} must be a whole number: {value!r}")
        if isinstance(value, int):
            return value, None
        if isinstance(value, str):
            cleaned = value.strip()
            if cleaned == "":
                return _ABSENT, None  # an empty cell leaves the field unset
            if _INT_PATTERN.match(cleaned):
                return int(cleaned), None
        return error("import_field_type", f"{field.name} must be a whole number: {value!r}")
    # text and choice
    if not isinstance(value, str):
        return error("import_field_type", f"{field.name} must be text: {value!r}")
    cleaned = _unguard_formula(value)
    if field.kind == "choice":
        choice = cleaned.strip().lower()
        if choice == "" and not field.required:
            return _ABSENT, None
        if choice not in field.choices:
            return error(
                "import_field_choice",
                f"{field.name} must be one of {', '.join(field.choices)}: {value!r}",
            )
        return choice, None
    if cleaned.strip() == "" and field.required:
        return error("import_field_blank", f"{field.name} must not be blank")
    return cleaned, None
