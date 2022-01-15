from __future__ import annotations

import pytest

from standfast.errors import ValidationError
from standfast.money import format_money, parse_money


@pytest.mark.parametrize(
    ("text", "cents"),
    [("0", 0), ("0.01", 1), ("12.50", 1250), (" 7 ", 700), ("1000.00", 100000)],
)
def test_parse_money_exact(text: str, cents: int) -> None:
    assert parse_money(text) == cents


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "money_blank"),
        ("abc", "money_invalid"),
        ("1.005", "money_fractional_cent"),
        ("-1.00", "money_negative"),
        ("NaN", "money_invalid"),
        ("Infinity", "money_invalid"),
    ],
)
def test_parse_money_refuses(text: str, code: str) -> None:
    with pytest.raises(ValidationError) as raised:
        parse_money(text)
    assert raised.value.code == code
    assert raised.value.exit_code == 2


@pytest.mark.parametrize(
    ("cents", "text"),
    [(0, "0.00"), (1, "0.01"), (1250, "12.50"), (-325, "-3.25")],
)
def test_format_money(cents: int, text: str) -> None:
    assert format_money(cents) == text
