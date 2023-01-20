"""Demand history and per-component forecasts.

Demand for a week is the units out on hire during that week (Monday
to Sunday): hire lines whose hire was reserved, on hire, off-hired
or closed, started on or before the week's end and not ended before
the week began. Draft and cancelled hires promised nothing and are
excluded. That level -- not new starts -- is what stock must cover,
so it is what the forecast projects.

History is read set-based for every component at once where a report
needs the whole catalogue; the per-component forecast reuses the same
query for one SKU. Arithmetic lives in :mod:`standfast.forecast_math`
(exact rationals); this module renders decimal strings at the edge.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import NotFoundError, ValidationError
from standfast.forecast_math import (
    ceil_units,
    decimal_text,
    forecast_series,
    linear_trend,
    moving_average,
)
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_positive_int, require_sku

MAX_HISTORY_WEEKS = 260


def week_start(day: date) -> date:
    """Monday of the week containing ``day``."""
    return day - timedelta(days=day.weekday())


def _history_weeks(as_of: date, weeks: int) -> list[date]:
    """The ``weeks`` Mondays ending with the last complete week.

    The current partial week is excluded: half a week of demand
    compared against whole weeks would drag every average down.
    """
    require_positive_int(weeks, field="history weeks")
    if weeks > MAX_HISTORY_WEEKS:
        raise ValidationError(
            f"history is at most {MAX_HISTORY_WEEKS} weeks", code="forecast_history_wide"
        )
    last_complete = week_start(as_of) - timedelta(weeks=1)
    return [last_complete - timedelta(weeks=offset) for offset in range(weeks - 1, -1, -1)]


def demand_by_component(conn: sqlite3.Connection, starts: list[date]) -> dict[int, list[int]]:
    """Weekly units-out per component id, aligned to ``starts``.

    One grouped query for the whole catalogue; weeks with no demand
    are filled with zero here, never left missing, because a missing
    week and a zero week forecast very differently.
    """
    if not starts:
        return {}
    rows = fetch_all(
        conn,
        "SELECT hl.component_id, h.start_date,"
        " COALESCE(h.actual_end_date, h.expected_end_date) AS end_date,"
        " SUM(hl.quantity) AS units"
        " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        " WHERE h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
        " AND h.start_date <= ?"
        " AND COALESCE(h.actual_end_date, h.expected_end_date) >= ?"
        " GROUP BY hl.component_id, h.start_date, end_date",
        ((starts[-1] + timedelta(days=6)).isoformat(), starts[0].isoformat()),
    )
    demand: dict[int, list[int]] = {}
    for row in rows:
        series = demand.setdefault(int(row["component_id"]), [0] * len(starts))
        hire_start = date.fromisoformat(str(row["start_date"]))
        hire_end = date.fromisoformat(str(row["end_date"]))
        for index, start in enumerate(starts):
            if hire_start <= start + timedelta(days=6) and hire_end >= start:
                series[index] += int(row["units"])
    return demand


def _component(conn: sqlite3.Connection, sku: str) -> Row:
    row = fetch_one(conn, "SELECT * FROM component_availability WHERE sku = ?", (sku,))
    if row is None:
        raise NotFoundError(f"component {sku} does not exist", code="component_not_found")
    return row


def demand_history(db: Database, *, sku: str, as_of: date, weeks: int = 26) -> Row:
    """Weekly units-out history for one component, zeros filled."""
    clean_sku = require_sku(sku)
    starts = _history_weeks(as_of, weeks)
    with db.read() as conn:
        component = _component(conn, clean_sku)
        series = demand_by_component(conn, starts).get(int(component["id"]), [0] * weeks)
    return {
        "sku": clean_sku,
        "as_of": as_of.isoformat(),
        "weeks": [
            {"week_start": start.isoformat(), "units_out": units}
            for start, units in zip(starts, series, strict=True)
        ],
    }


def forecast_component(
    db: Database,
    *,
    sku: str,
    as_of: date,
    horizon_weeks: int = 8,
    history_weeks: int = 26,
    window: int = 8,
) -> Row:
    """Forecast units-out for the next ``horizon_weeks`` Mondays."""
    clean_sku = require_sku(sku)
    require_positive_int(horizon_weeks, field="horizon weeks")
    starts = _history_weeks(as_of, history_weeks)
    future = [week_start(as_of) + timedelta(weeks=offset) for offset in range(horizon_weeks)]
    with db.read() as conn:
        component = _component(conn, clean_sku)
        series = demand_by_component(conn, starts).get(int(component["id"]), [0] * history_weeks)
    rows = forecast_series(starts, series, future, window=window)
    _intercept, slope = linear_trend(series)
    return {
        "sku": clean_sku,
        "as_of": as_of.isoformat(),
        "history_weeks": history_weeks,
        "window_weeks": window,
        "level_units": decimal_text(moving_average(series, window)),
        "trend_units_per_week": decimal_text(slope),
        "available": int(component["available"]),
        "weeks": [
            {
                "week_start": row.week_start.isoformat(),
                "forecast_units": decimal_text(row.point),
                "forecast_units_ceil": ceil_units(row.point),
                "lower_units": decimal_text(row.lower),
                "upper_units": decimal_text(row.upper),
                "seasonal_index": decimal_text(row.seasonal_index),
            }
            for row in rows
        ],
    }


def forecast_peak(
    starts: list[date], series: list[int], future: list[date], *, window: int = 8
) -> tuple[Fraction, Fraction]:
    """``(peak point, mean point)`` over a horizon, for risk reports."""
    rows = forecast_series(starts, series, future, window=window)
    points = [row.point for row in rows]
    return max(points), sum(points, Fraction(0)) / len(points)
