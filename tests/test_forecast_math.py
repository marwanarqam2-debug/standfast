from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction

import pytest

from standfast.errors import ValidationError
from standfast.forecast_math import (
    ceil_units,
    decimal_text,
    forecast_series,
    linear_trend,
    moving_average,
    residual_deviation,
    seasonal_indices,
)


def _weeks(start: date, count: int) -> list[date]:
    return [start + timedelta(weeks=index) for index in range(count)]


def test_moving_average_exact() -> None:
    assert moving_average([10, 20, 30, 40], 2) == Fraction(35)
    assert moving_average([1, 2], 8) == Fraction(3, 2)
    with pytest.raises(ValidationError):
        moving_average([1], 0)


def test_linear_trend_exact() -> None:
    intercept, slope = linear_trend([10, 12, 14, 16])
    assert (intercept, slope) == (Fraction(10), Fraction(2))
    intercept, slope = linear_trend([5, 9])
    assert (intercept, slope) == (Fraction(7), Fraction(0))
    # Noisy series: hand-checked normal equations.
    intercept, slope = linear_trend([0, 0, 10])
    assert slope == Fraction(5)
    assert intercept == Fraction(-5, 3)


def test_seasonal_indices() -> None:
    starts = [date(2026, 1, 5), date(2026, 1, 12), date(2026, 7, 6), date(2026, 7, 13)]
    indices = seasonal_indices(starts, [10, 10, 30, 30])
    assert indices[1] == Fraction(1, 2)
    assert indices[7] == Fraction(3, 2)
    assert indices[3] == Fraction(1)
    assert seasonal_indices(starts, [0, 0, 0, 0])[1] == Fraction(1)


def test_residual_deviation_zero_on_line() -> None:
    assert residual_deviation([10, 12, 14, 16]) == 0


def test_forecast_series_point_and_interval() -> None:
    starts = _weeks(date(2026, 1, 5), 8)
    future = _weeks(date(2026, 3, 2), 2)
    rows = forecast_series(starts, [10, 12, 14, 16, 18, 20, 22, 24], future, window=4)
    # level = mean(18,20,22,24)=21, slope=2, March index 1 (no data).
    assert rows[0]["point"] == Fraction(23)
    assert rows[1]["point"] == Fraction(25)
    assert rows[0]["lower"] == rows[0]["point"]
    assert rows[0]["upper"] == rows[0]["point"]


def test_forecast_floors_at_zero_and_validates() -> None:
    starts = _weeks(date(2026, 1, 5), 4)
    rows = forecast_series(starts, [40, 30, 20, 10], _weeks(date(2026, 2, 2), 6), window=2)
    assert rows[-1]["point"] == 0
    assert rows[-1]["lower"] == 0
    with pytest.raises(ValidationError):
        forecast_series(starts[:3], [1, 2, 3], _weeks(date(2026, 2, 2), 1))
    with pytest.raises(ValidationError):
        forecast_series(starts, [1, 2, 3, 4], [])
    with pytest.raises(ValidationError):
        forecast_series(starts, [1, 2, 3, -4], _weeks(date(2026, 2, 2), 1))


def test_decimal_text_and_ceil() -> None:
    assert decimal_text(Fraction(1, 3)) == "0.3333"
    assert decimal_text(Fraction(2, 3), 2) == "0.67"
    assert ceil_units(Fraction(21, 2)) == 11
    assert ceil_units(Fraction(10)) == 10
    assert ceil_units(Fraction(0)) == 0
