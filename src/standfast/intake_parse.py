"""Parsing EDI order files: CSV and JSON, strictly.

The file formats are a contract with the sender, documented in
docs/intake.md. Parsing is syntactic only -- shapes, types, dates,
ranges -- and produces one :class:`ParsedOrder` per order with every
problem found listed in ``errors`` rather than failing on the first:
a sender fixing a file needs the whole list, not one error per
round trip. Whether the customer, site and SKUs exist is the
service's question, answered against the database.

Nothing is guessed: unknown fields are errors, a boolean is not an
integer, ``"12.0"`` is not a quantity, and a quote without a
``valid_until`` is invalid rather than silently given one.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from standfast.errors import ValidationError
from standfast.validate import parse_date, require_sku

INTAKE_FORMATS = ("csv", "json")
ORDER_KINDS = ("hire", "quote")

_ORDER_FIELDS = {
    "idempotency_key",
    "kind",
    "customer_id",
    "customer_name",
    "site_id",
    "start_date",
    "end_date",
    "valid_until",
    "deposit_cents",
    "notes",
    "lines",
}
_LINE_FIELDS = {"sku", "quantity", "weekly_rate_cents"}
_CSV_COLUMNS = (
    "idempotency_key",
    "kind",
    "customer_id",
    "customer_name",
    "site_id",
    "start_date",
    "end_date",
    "valid_until",
    "deposit_cents",
    "notes",
    "sku",
    "quantity",
    "weekly_rate_cents",
)
_CSV_HEADER_FIELDS = tuple(column for column in _CSV_COLUMNS if column not in _LINE_FIELDS)
_INT_TEXT = re.compile(r"^-?\d+$")


@dataclass
class ParsedLine:
    sku: str
    quantity: int
    weekly_rate_cents: int | None


@dataclass
class ParsedOrder:
    """One order as parsed; ``errors`` empty means syntactically valid."""

    row_number: int
    idempotency_key: str
    payload: dict[str, Any]
    kind: str | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    site_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    valid_until: date | None = None
    deposit_cents: int = 0
    notes: str | None = None
    lines: list[ParsedLine] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text_field(
    order: ParsedOrder, raw: dict[str, Any], name: str, *, required: bool = False
) -> str | None:
    value = raw.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            order.errors.append(f"{name} is required")
        return None
    if not isinstance(value, str):
        order.errors.append(f"{name} must be text")
        return None
    return value.strip()


def _int_field(
    order: ParsedOrder,
    raw: dict[str, Any],
    name: str,
    *,
    required: bool = False,
    minimum: int | None = None,
) -> int | None:
    value = raw.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            order.errors.append(f"{name} is required")
        return None
    if isinstance(value, str):
        if not _INT_TEXT.match(value.strip()):
            order.errors.append(f"{name} must be a whole number: {value!r}")
            return None
        value = int(value.strip())
    if not _is_int(value):
        order.errors.append(f"{name} must be a whole number: {value!r}")
        return None
    if minimum is not None and value < minimum:
        order.errors.append(f"{name} must be at least {minimum}: {value}")
        return None
    return value


def _date_field(
    order: ParsedOrder, raw: dict[str, Any], name: str, *, required: bool = False
) -> date | None:
    value = _text_field(order, raw, name, required=required)
    if value is None:
        return None
    try:
        return parse_date(value, field=name)
    except ValidationError as exc:
        order.errors.append(exc.message)
        return None


def _parse_line(order: ParsedOrder, raw: Any, position: int) -> None:
    label = f"line {position}"
    if not isinstance(raw, dict):
        order.errors.append(f"{label} must be an object")
        return
    unknown = sorted(set(raw) - _LINE_FIELDS)
    if unknown:
        order.errors.append(f"{label} has unknown field(s): {', '.join(unknown)}")
    sku_text = _text_field(order, raw, "sku", required=True)
    sku: str | None = None
    if sku_text is not None:
        try:
            sku = require_sku(sku_text)
        except ValidationError as exc:
            order.errors.append(f"{label}: {exc.message}")
    quantity = _int_field(order, raw, "quantity", required=True, minimum=1)
    rate = _int_field(order, raw, "weekly_rate_cents", minimum=0)
    if sku is not None and quantity is not None:
        order.lines.append(ParsedLine(sku=sku, quantity=quantity, weekly_rate_cents=rate))


def _finish_order(order: ParsedOrder, raw: dict[str, Any]) -> ParsedOrder:
    unknown = sorted(set(raw) - _ORDER_FIELDS)
    if unknown:
        order.errors.append(f"unknown field(s): {', '.join(unknown)}")
    kind = _text_field(order, raw, "kind", required=True)
    if kind is not None:
        kind = kind.lower()
        if kind not in ORDER_KINDS:
            order.errors.append(f"kind must be one of {', '.join(ORDER_KINDS)}: {kind!r}")
            kind = None
    order.kind = kind
    order.customer_id = _int_field(order, raw, "customer_id", minimum=1)
    order.customer_name = _text_field(order, raw, "customer_name")
    if (
        order.customer_id is None
        and order.customer_name is None
        and not any("customer_id" in error for error in order.errors)
    ):
        order.errors.append("customer_id or customer_name is required")
    order.site_id = _int_field(order, raw, "site_id", minimum=1)
    order.start_date = _date_field(order, raw, "start_date", required=True)
    order.end_date = _date_field(order, raw, "end_date", required=True)
    if (
        order.start_date is not None
        and order.end_date is not None
        and order.end_date < order.start_date
    ):
        order.errors.append(
            f"end_date {order.end_date.isoformat()} is before "
            f"start_date {order.start_date.isoformat()}"
        )
    order.valid_until = _date_field(order, raw, "valid_until")
    if (
        kind == "quote"
        and order.valid_until is None
        and not any("valid_until" in error for error in order.errors)
    ):
        order.errors.append("valid_until is required for a quote order")
    if kind == "hire" and order.valid_until is not None:
        order.errors.append("valid_until applies to quote orders only")
    deposit = _int_field(order, raw, "deposit_cents", minimum=0)
    order.deposit_cents = deposit if deposit is not None else 0
    order.notes = _text_field(order, raw, "notes")
    raw_lines = raw.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        order.errors.append("lines must be a non-empty list")
    else:
        for position, raw_line in enumerate(raw_lines, start=1):
            _parse_line(order, raw_line, position)
        skus = [line.sku for line in order.lines]
        if len(set(skus)) != len(skus):
            order.errors.append("lines repeat a sku; combine quantities into one line")
    return order


def _key_of(order: ParsedOrder, raw: dict[str, Any]) -> None:
    key = _text_field(order, raw, "idempotency_key", required=True)
    if key is not None and len(key) > 200:
        order.errors.append("idempotency_key must be at most 200 characters")
        key = None
    order.idempotency_key = key or ""


def parse_json_orders(content: str) -> list[ParsedOrder]:
    """Parse a JSON order file: ``{"orders": [...]}`` or a bare list."""
    try:
        document = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"intake file is not valid JSON: {exc.msg} at line {exc.lineno}",
            code="intake_json_invalid",
        ) from exc
    if isinstance(document, dict):
        unknown = sorted(set(document) - {"orders"})
        if unknown:
            raise ValidationError(
                f"intake document has unknown field(s): {', '.join(unknown)}",
                code="intake_document_invalid",
            )
        raw_orders = document.get("orders")
    else:
        raw_orders = document
    if not isinstance(raw_orders, list) or not raw_orders:
        raise ValidationError("intake file contains no orders", code="intake_no_orders")
    orders: list[ParsedOrder] = []
    for position, raw in enumerate(raw_orders, start=1):
        if not isinstance(raw, dict):
            order = ParsedOrder(row_number=position, idempotency_key="", payload={})
            order.errors.append("order must be an object")
            orders.append(order)
            continue
        order = ParsedOrder(row_number=position, idempotency_key="", payload=raw)
        _key_of(order, raw)
        orders.append(_finish_order(order, raw))
    return orders


def parse_csv_orders(content: str) -> list[ParsedOrder]:
    """Parse a CSV order file: one row per line, grouped by key.

    Header fields repeat on every row of an order and must agree;
    a disagreement is an error on the order, never a silent pick.
    """
    reader = csv.DictReader(io.StringIO(content))
    if reader.fieldnames is None:
        raise ValidationError("intake file is empty", code="intake_no_orders")
    header = [name.strip() for name in reader.fieldnames]
    unknown = sorted(set(header) - set(_CSV_COLUMNS))
    if unknown:
        raise ValidationError(
            f"intake CSV has unknown column(s): {', '.join(unknown)}",
            code="intake_csv_invalid",
        )
    missing = [column for column in _CSV_COLUMNS if column not in header]
    if missing:
        raise ValidationError(
            f"intake CSV is missing column(s): {', '.join(missing)}",
            code="intake_csv_invalid",
        )
    grouped: dict[str, ParsedOrder] = {}
    sequence: list[ParsedOrder] = []
    for row_number, row in enumerate(reader, start=2):
        if row is None or all(not (value or "").strip() for value in row.values()):
            continue
        key = (row.get("idempotency_key") or "").strip()
        header_raw = {name: (row.get(name) or "").strip() or None for name in _CSV_HEADER_FIELDS}
        line_raw = {name: (row.get(name) or "").strip() or None for name in _LINE_FIELDS}
        existing = grouped.get(key) if key else None
        if existing is None:
            payload: dict[str, Any] = {**header_raw, "lines": [line_raw]}
            order = ParsedOrder(row_number=row_number, idempotency_key="", payload=payload)
            _key_of(order, header_raw)
            grouped[key] = order
            sequence.append(order)
        else:
            order = existing
            for name in _CSV_HEADER_FIELDS:
                if name == "idempotency_key":
                    continue
                if order.payload.get(name) != header_raw.get(name):
                    message = f"rows for this order disagree on {name}"
                    if message not in order.errors:
                        order.errors.append(message)
            order.payload["lines"].append(line_raw)
    if not sequence:
        raise ValidationError("intake file contains no orders", code="intake_no_orders")
    return [_finish_order(order, order.payload) for order in sequence]


def parse_orders(content: str, format: str) -> list[ParsedOrder]:
    """Parse an intake file in ``format`` (``csv`` or ``json``)."""
    cleaned = format.strip().lower()
    if cleaned not in INTAKE_FORMATS:
        raise ValidationError(
            f"intake format must be one of {', '.join(INTAKE_FORMATS)}: {format!r}",
            code="intake_format_invalid",
        )
    if not content.strip():
        raise ValidationError("intake file is empty", code="intake_no_orders")
    if cleaned == "json":
        return parse_json_orders(content)
    return parse_csv_orders(content)
