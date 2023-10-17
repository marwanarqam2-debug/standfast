"""Intake file parsing: strict shapes, whole error lists, no guessing."""

from __future__ import annotations

import json

import pytest

from standfast.errors import ValidationError
from standfast.intake_parse import parse_orders

GOOD = {
    "idempotency_key": "EDI-1",
    "kind": "hire",
    "customer_id": 3,
    "start_date": "2026-02-01",
    "end_date": "2026-02-15",
    "lines": [{"sku": "tube-48", "quantity": 100}],
}


def test_json_orders_document_and_bare_list() -> None:
    for content in (json.dumps({"orders": [GOOD]}), json.dumps([GOOD])):
        orders = parse_orders(content, "json")
        assert len(orders) == 1
        order = orders[0]
        assert order.valid and order.kind == "hire" and order.customer_id == 3
        assert order.lines[0].sku == "TUBE-48" and order.lines[0].quantity == 100
        assert order.deposit_cents == 0


def test_json_errors_are_collected_not_first_only() -> None:
    bad = {
        "kind": "rental",
        "start_date": "01/02/2026",
        "end_date": "2026-01-01",
        "deposit_cents": -5,
        "surprise": True,
        "lines": [{"sku": "!!", "quantity": 0, "weekly_rate_cents": 1.5}],
    }
    orders = parse_orders(json.dumps([bad]), "json")
    errors = orders[0].errors
    assert not orders[0].valid
    joined = " | ".join(errors)
    for fragment in (
        "idempotency_key is required",
        "kind must be one of",
        "customer_id or customer_name is required",
        "start_date must be an ISO date",
        "deposit_cents must be at least 0",
        "unknown field(s): surprise",
        "quantity must be at least 1",
        "weekly_rate_cents must be a whole number",
    ):
        assert fragment in joined, fragment


def test_boolean_is_not_an_integer_and_float_quantity_refused() -> None:
    bad = {**GOOD, "customer_id": True, "lines": [{"sku": "TUBE-48", "quantity": 2.0}]}
    orders = parse_orders(json.dumps([bad]), "json")
    joined = " | ".join(orders[0].errors)
    assert "customer_id must be a whole number" in joined
    assert "quantity must be a whole number" in joined


def test_quote_needs_valid_until_and_hire_refuses_it() -> None:
    quote = {**GOOD, "kind": "quote"}
    orders = parse_orders(json.dumps([quote]), "json")
    assert "valid_until is required for a quote order" in orders[0].errors
    hire = {**GOOD, "valid_until": "2026-01-20"}
    orders = parse_orders(json.dumps([hire]), "json")
    assert "valid_until applies to quote orders only" in orders[0].errors


def test_end_before_start_and_repeated_sku() -> None:
    bad = {
        **GOOD,
        "end_date": "2026-01-01",
        "lines": [
            {"sku": "TUBE-48", "quantity": 1},
            {"sku": "TUBE-48", "quantity": 2},
        ],
    }
    orders = parse_orders(json.dumps([bad]), "json")
    joined = " | ".join(orders[0].errors)
    assert "is before start_date" in joined
    assert "lines repeat a sku" in joined


def test_file_level_refusals() -> None:
    with pytest.raises(ValidationError) as exc:
        parse_orders("{not json", "json")
    assert exc.value.code == "intake_json_invalid"
    with pytest.raises(ValidationError) as exc:
        parse_orders('{"orders": [], "extra": 1}', "json")
    assert exc.value.code == "intake_document_invalid"
    with pytest.raises(ValidationError) as exc:
        parse_orders("[]", "json")
    assert exc.value.code == "intake_no_orders"
    with pytest.raises(ValidationError) as exc:
        parse_orders("x", "xml")
    assert exc.value.code == "intake_format_invalid"
    with pytest.raises(ValidationError):
        parse_orders("  ", "csv")


CSV_HEADER = (
    "idempotency_key,kind,customer_id,customer_name,site_id,start_date,end_date,"
    "valid_until,deposit_cents,notes,sku,quantity,weekly_rate_cents"
)


def test_csv_groups_lines_by_key() -> None:
    content = (
        CSV_HEADER + "\n"
        "EDI-9,hire,3,,,2026-02-01,2026-02-15,,500,,TUBE-48,100,\n"
        "EDI-9,hire,3,,,2026-02-01,2026-02-15,,500,,BOARD-13,40,250\n"
        "EDI-10,quote,,Acme,,2026-03-01,2026-03-08,2026-02-20,,,TUBE-48,10,\n"
    )
    orders = parse_orders(content, "csv")
    assert [order.idempotency_key for order in orders] == ["EDI-9", "EDI-10"]
    assert orders[0].valid and len(orders[0].lines) == 2
    assert orders[0].deposit_cents == 500
    assert orders[0].lines[1].weekly_rate_cents == 250
    assert orders[1].valid and orders[1].customer_name == "Acme"
    assert orders[0].row_number == 2 and orders[1].row_number == 4


def test_csv_header_disagreement_is_an_order_error() -> None:
    content = (
        CSV_HEADER + "\n"
        "EDI-9,hire,3,,,2026-02-01,2026-02-15,,,,TUBE-48,100,\n"
        "EDI-9,hire,4,,,2026-02-01,2026-02-15,,,,BOARD-13,40,\n"
    )
    orders = parse_orders(content, "csv")
    assert "rows for this order disagree on customer_id" in orders[0].errors


def test_csv_unknown_and_missing_columns_refused() -> None:
    with pytest.raises(ValidationError) as exc:
        parse_orders(CSV_HEADER + ",extra\n", "csv")
    assert exc.value.code == "intake_csv_invalid"
    with pytest.raises(ValidationError):
        parse_orders("idempotency_key,kind\nEDI-1,hire\n", "csv")


def test_csv_decimal_quantity_refused() -> None:
    content = CSV_HEADER + "\nEDI-9,hire,3,,,2026-02-01,2026-02-15,,,,TUBE-48,10.0,\n"
    orders = parse_orders(content, "csv")
    assert any("quantity must be a whole number" in e for e in orders[0].errors)
