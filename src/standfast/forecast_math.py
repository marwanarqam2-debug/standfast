"""Exact demand-forecast arithmetic: averages, trend, seasonality.

Everything here is rational arithmetic (:class:`fractions.Fraction`)
over integer weekly demand, so a forecast reconciles exactly with the
history beside it and never drifts with binary floating point. The
model is deliberately plain and documented rather than clever:

* level -- the mean of the last ``window`` weeks (moving average);
* trend -- the least-squares slope over the whole history, in units
  per week, damped to zero when fewer than three weeks exist;
* seasonal index -- for each calendar month, mean demand in that
  month divided by overall mean demand (1 when a month has no data
  or the overall mean is zero).

The point forecast for a future week is
``max(0, (level + trend * steps_ahead) * seasonal_index[month])``.
The interval is point +/- 1.96 * residual standard deviation of the
in-sample one-step residuals, floored at zero; it is a statement of
past variability, not a promise. Callers render Fractions as decimal
strings at the edge.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from standfast.errors import ValidationError

MIN_HISTORY_WEEKS = 4
MAX_FORECAST_WEEKS = 52


def require_history(values: list[int]) -> list[int]:
    if len(values) < MIN_HISTORY_WEEKS:
        raise ValidationError(
            f"forecasting needs at least {MIN_HISTORY_WEEKS} weeks of demand "
            f"history, got {len(values)}",
            code="forecast_history_short",
        )
    if any(value < 0 for value in values):
        raise ValidationError("demand history cannot be negative", code="forecast_history_invalid")
    return values


def moving_average(values: list[int], window: int) -> Fraction:
    """Mean of the last ``window`` values (all of them if shorter)."""
    if window <= 0:
        raise ValidationError("moving-average window must be positive", code="forecast_window")
    tail = values[-window:]
    return Fraction(sum(tail), len(tail))


def linear_trend(values: list[int]) -> tuple[Fraction, Fraction]:
    """Least-squares ``(intercept, slope)`` over weeks ``0..n-1``.

    Exact rational solution of the normal equations. With fewer than
    three points the slope is reported as zero and the intercept as
    the mean: two points always fit perfectly and say nothing.
    """
    count = len(values)
    mean = Fraction(sum(values), count)
    if count < 3:
        return mean, Fraction(0)
    sum_x = Fraction(count * (count - 1), 2)
    sum_x2 = Fraction((count - 1) * count * (2 * count - 1), 6)
    sum_y = Fraction(sum(values))
    sum_xy = Fraction(sum(index * value for index, value in enumerate(values)))
    denominator = count * sum_x2 - sum_x * sum_x
    slope = (count * sum_xy - sum_x * sum_y) / denominator
    intercept = (sum_y - slope * sum_x) / count
    return intercept, slope


def seasonal_indices(week_starts: list[date], values: list[int]) -> dict[int, Fraction]:
    """Per-month index: month mean / overall mean, 1 without data."""
    if len(week_starts) != len(values):
        raise ValidationError(
            "week starts and demand values must align", code="forecast_history_invalid"
        )
    overall = Fraction(sum(values), len(values)) if values else Fraction(0)
    totals: dict[int, int] = {}
    counts: dict[int, int] = {}
    for start, value in zip(week_starts, values, strict=True):
        totals[start.month] = totals.get(start.month, 0) + value
        counts[start.month] = counts.get(start.month, 0) + 1
    indices: dict[int, Fraction] = {}
    for month in range(1, 13):
        if month not in counts or overall == 0:
            indices[month] = Fraction(1)
        else:
            indices[month] = Fraction(totals[month], counts[month]) / overall
    return indices


def residual_deviation(values: list[int]) -> Fraction:
    """Root-mean-square residual around the fitted trend line.

    Computed rationally then square-rooted via Decimal at 28 digits;
    returned as a Fraction of that decimal so downstream arithmetic
    stays exact given the stated precision.
    """
    intercept, slope = linear_trend(values)
    squared = sum(
        (
            (Fraction(value) - (intercept + slope * index)) ** 2
            for index, value in enumerate(values)
        ),
        Fraction(0),
    )
    mean_square = squared / len(values)
    root = (Decimal(mean_square.numerator) / Decimal(mean_square.denominator)).sqrt()
    return Fraction(root)


@dataclass(frozen=True)
class ForecastWeek:
    week_start: date
    point: Fraction
    lower: Fraction
    upper: Fraction
    seasonal_index: Fraction


def forecast_series(
    week_starts: list[date],
    values: list[int],
    future_starts: list[date],
    *,
    window: int = 8,
) -> list[ForecastWeek]:
    """Point and interval forecast for each future week start."""
    require_history(values)
    if not future_starts:
        raise ValidationError("forecast horizon must be at least one week", code="forecast_horizon")
    if len(future_starts) > MAX_FORECAST_WEEKS:
        raise ValidationError(
            f"forecast horizon is at most {MAX_FORECAST_WEEKS} weeks", code="forecast_horizon"
        )
    level = moving_average(values, window)
    _intercept, slope = linear_trend(values)
    indices = seasonal_indices(week_starts, values)
    deviation = residual_deviation(values)
    margin = Fraction(196, 100) * deviation
    rows: list[ForecastWeek] = []
    for steps, start in enumerate(future_starts, start=1):
        base = level + slope * steps
        point = max(Fraction(0), base * indices[start.month])
        rows.append(
            ForecastWeek(
                week_start=start,
                point=point,
                lower=max(Fraction(0), point - margin),
                upper=point + margin,
                seasonal_index=indices[start.month],
            )
        )
    return rows


def decimal_text(value: Fraction, places: int = 4) -> str:
    """Render a Fraction as a fixed-place decimal string, half-up."""
    quantum = Decimal(1).scaleb(-places)
    rendered = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(
        quantum, rounding=ROUND_HALF_UP
    )
    return str(rendered)


def ceil_units(value: Fraction) -> int:
    """Whole units needed to cover a fractional forecast."""
    return -(-value.numerator // value.denominator)
