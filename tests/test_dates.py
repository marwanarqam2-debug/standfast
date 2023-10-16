"""Calendar helpers: clamping, month starts, periods, datetimes."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from standfast.dates import (
    add_month_starts,
    add_months,
    format_datetime,
    month_label,
    parse_datetime,
    parse_period,
)
from standfast.errors import ValidationError


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2026, 1, 31), 1, date(2026, 2, 28)),
        (date(2028, 1, 31), 1, date(2028, 2, 29)),
        (date(2026, 1, 31), 2, date(2026, 3, 31)),
        (date(2026, 12, 15), 1, date(2027, 1, 15)),
        (date(2026, 3, 31), -1, date(2026, 2, 28)),
        (date(2026, 6, 15), 0, date(2026, 6, 15)),
    ],
)
def test_add_months_clamps(start: date, months: int, expected: date) -> None:
    assert add_months(start, months) == expected


def test_add_month_starts_ignores_day() -> None:
    assert add_month_starts(date(2026, 1, 31), 1) == date(2026, 2, 1)
    assert add_month_starts(date(2026, 12, 15), 1) == date(2027, 1, 1)


def test_month_label_and_period_round_trip() -> None:
    assert month_label(date(2026, 3, 9)) == "2026-03"
    assert parse_period("2026-03") == date(2026, 3, 1)


@pytest.mark.parametrize("bad", ["2026-3", "2026/03", "2026-13", "x", "2026-00"])
def test_parse_period_refuses_junk(bad: str) -> None:
    with pytest.raises(ValidationError):
        parse_period(bad)


def test_parse_datetime_minute_precision() -> None:
    parsed = parse_datetime("2026-01-05T08:30")
    assert parsed == datetime(2026, 1, 5, 8, 30)
    assert format_datetime(parsed) == "2026-01-05T08:30"


@pytest.mark.parametrize(
    "bad",
    ["2026-01-05", "2026-01-05T08:30:15", "2026-01-05T08:30+02:00", "08:30", "junk"],
)
def test_parse_datetime_refuses_loose_forms(bad: str) -> None:
    with pytest.raises(ValidationError):
        parse_datetime(bad)
