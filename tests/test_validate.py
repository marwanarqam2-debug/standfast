from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import StateError, ValidationError
from standfast.validate import (
    parse_date,
    require_actor,
    require_date_range,
    require_positive_int,
    require_sku,
    require_status,
    require_text,
)


def test_require_text_strips_and_refuses_blank() -> None:
    assert require_text("  Acme  ", field="name") == "Acme"
    with pytest.raises(ValidationError) as raised:
        require_text("   ", field="name")
    assert raised.value.code == "text_blank"


def test_require_actor() -> None:
    assert require_actor(" sam ") == "sam"
    for bad in (None, "", "  "):
        with pytest.raises(ValidationError) as raised:
            require_actor(bad)
        assert raised.value.code == "actor_required"


def test_require_sku_normalises_case() -> None:
    assert require_sku("tube-48-3m") == "TUBE-48-3M"
    with pytest.raises(ValidationError):
        require_sku("tube 48")


def test_require_positive_int() -> None:
    assert require_positive_int(3, field="quantity") == 3
    with pytest.raises(ValidationError):
        require_positive_int(0, field="quantity")


def test_parse_date() -> None:
    assert parse_date("2026-12-24") == date(2026, 12, 24)
    with pytest.raises(ValidationError) as raised:
        parse_date("24/12/2026")
    assert raised.value.code == "date_invalid"


def test_require_date_range() -> None:
    require_date_range(date(2026, 1, 1), date(2026, 1, 1), start_field="a", end_field="b")
    with pytest.raises(ValidationError) as raised:
        require_date_range(date(2026, 1, 2), date(2026, 1, 1), start_field="a", end_field="b")
    assert raised.value.code == "date_range_invalid"


def test_require_status_allows_listed_and_refuses_others() -> None:
    require_status({"status": "draft"}, ("draft", "sent"), "no", code="x_state")
    with pytest.raises(StateError) as raised:
        require_status({"status": "closed"}, ("draft",), "record is closed", code="x_state")
    assert raised.value.code == "x_state"
    assert raised.value.exit_code == 1
    assert raised.value.message == "record is closed"


def test_require_status_derives_message_from_label_and_tail() -> None:
    row = {"reference": "H-0001", "status": "closed"}
    with pytest.raises(StateError) as raised:
        require_status(
            row, ("draft",), code="hire_extend_locked", label="hire", tail=" and cannot be extended"
        )
    assert raised.value.message == "hire H-0001 is closed and cannot be extended"
    require_status({"reference": "H-1", "status": "draft"}, ("draft",), code="x", label="hire")
