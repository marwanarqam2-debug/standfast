from __future__ import annotations

import pytest

from standfast.errors import ValidationError
from standfast.import_fields import coerce_row, parse_import_text


def test_parse_csv_row_numbers_and_blank_lines() -> None:
    rows = parse_import_text(
        "customers", "name,email\nAcme,ops@acme.example\n\nBeta,\n", format="csv"
    )
    assert [number for number, _ in rows] == [2, 4]
    assert rows[0][1]["name"] == "Acme"


def test_parse_csv_unknown_and_missing_identity_refused() -> None:
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", "name,favourite_colour\nAcme,blue\n", format="csv")
    assert raised.value.code == "import_unknown_field"
    with pytest.raises(ValidationError) as raised:
        parse_import_text("components", "name,category\nTube,tube\n", format="csv")
    assert raised.value.code == "import_identity_missing"
    with pytest.raises(ValidationError):
        parse_import_text("customers", "", format="csv")
    with pytest.raises(ValidationError):
        parse_import_text("customers", "name,name\nAcme,Acme\n", format="csv")
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", "name\nAcme,extra\n", format="csv")
    assert raised.value.code == "import_row_malformed"


def test_parse_json_shapes() -> None:
    assert parse_import_text("customers", '[{"name": "Acme"}]', format="json")[0][0] == 1
    envelope = (
        '{"format": "standfast-export", "format_version": 1,'
        ' "entities": {"customers": [{"name": "Acme"}]}}'
    )
    assert parse_import_text("customers", envelope, format="json")[0][1]["name"] == "Acme"
    assert parse_import_text("customers", '{"customers": []}', format="json") == []
    rows = parse_import_text("customers", '[{"name": "Acme"}, 42]', format="json")
    values, errors = coerce_row("customers", rows[1][1])
    assert values == {}
    assert errors[0]["code"] == "import_row_malformed"
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", "not json", format="json")
    assert raised.value.code == "import_json_invalid"
    with pytest.raises(ValidationError) as raised:
        parse_import_text(
            "customers",
            '{"format": "standfast-export", "format_version": 99, "entities": {}}',
            format="json",
        )
    assert raised.value.code == "import_format_too_new"
    with pytest.raises(ValidationError):
        parse_import_text("hires", "[]", format="json")
    with pytest.raises(ValidationError):
        parse_import_text("customers", "[]", format="yaml")


def test_coerce_row_types_unknown_and_metadata() -> None:
    values, errors = coerce_row(
        "components",
        {
            "id": 7,
            "created_at": "2026-01-01T00:00:00+00:00",
            "sku": "TUBE-48",
            "name": "Tube",
            "category": "TUBE",
            "stock_total": "120",
            "weekly_hire_rate_cents": 85,
            "bogus": 1,
        },
    )
    assert values["stock_total"] == 120
    assert values["category"] == "tube"
    assert "id" not in values and "created_at" not in values
    assert [error["code"] for error in errors] == ["import_unknown_field"]


def test_coerce_row_collects_every_field_error() -> None:
    values, errors = coerce_row(
        "components",
        {"name": 5, "category": "scaffold", "stock_total": 1.5, "weight_grams": True},
    )
    codes = {(error["field"], error["code"]) for error in errors}
    assert ("sku", "import_identity_missing") in codes
    assert ("name", "import_field_type") in codes
    assert ("category", "import_field_choice") in codes
    assert ("stock_total", "import_field_type") in codes
    assert ("weight_grams", "import_field_type") in codes
    assert values == {}


def test_coerce_row_empty_cells_and_formula_unguard() -> None:
    values, errors = coerce_row(
        "customers", {"name": "'=Acme", "email": "", "credit_limit_cents": "", "status": ""}
    )
    assert errors == []
    assert values == {"name": "=Acme", "email": ""}
    values, errors = coerce_row("customers", {"name": "  "})
    assert errors[0]["code"] == "import_field_blank"
    values, errors = coerce_row("customers", {"name": None})
    assert errors[0]["code"] == "import_field_blank"
