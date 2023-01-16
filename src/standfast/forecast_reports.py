"""Forecast risk, purchase recommendations and backtesting.

The comparison that matters: forecast peak units-out over the
horizon against the fleet that can serve it -- serviceable on hand
plus what is already on order. (Available stock already subtracts
units committed to current hires, so comparing the forecast against
available would double-count today's hires.) A shortfall means the
forecast says the yard will turn work away or sub-hire; the purchase
recommendation sizes an order to cover it, honouring the cheapest
supplier's minimum order and lead time.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.analytics.common import basis_points
from standfast.errors import ValidationError
from standfast.forecast_math import ceil_units, decimal_text, forecast_series
from standfast.forecasting import _history_weeks, demand_by_component, demand_history, week_start
from standfast.stock_position import stock_positions
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_positive_int


def _risk_rows(
    db: Database, *, as_of: date, horizon_weeks: int, history_weeks: int, window: int
) -> list[Row]:
    require_positive_int(horizon_weeks, field="horizon weeks")
    starts = _history_weeks(as_of, history_weeks)
    future = [week_start(as_of) + timedelta(weeks=offset) for offset in range(horizon_weeks)]
    with db.read() as conn:
        positions = stock_positions(conn)
        demand = demand_by_component(conn, starts)
    rows: list[Row] = []
    for position in positions:
        series = demand.get(int(position["component_id"]), [0] * history_weeks)
        forecast = forecast_series(starts, series, future, window=window)
        peak = max(week.point for week in forecast)
        mean = sum((week.point for week in forecast), Fraction(0)) / len(forecast)
        fleet = int(position["serviceable_on_hand"]) + int(position["on_order"])
        shortfall = max(0, ceil_units(peak) - fleet)
        reorder_shortfall = (
            max(0, int(position["reorder_point"]) - int(position["position"]))
            if int(position["reorder_point"]) > 0
            else 0
        )
        if shortfall > 0:
            risk = "high"
        elif reorder_shortfall > 0:
            risk = "medium"
        elif fleet > 0 and peak * 5 > fleet * 4:
            risk = "low"
        else:
            risk = "none"
        rows.append(
            {
                **position,
                "forecast_peak_units": decimal_text(peak),
                "forecast_mean_units": decimal_text(mean),
                "fleet_units": fleet,
                "shortfall_quantity": shortfall,
                "reorder_shortfall_quantity": reorder_shortfall,
                "risk": risk,
            }
        )
    order = {"high": 0, "medium": 1, "low": 2, "none": 3}
    rows.sort(key=lambda row: (order[str(row["risk"])], str(row["sku"])))
    return rows


def stock_out_risk(
    db: Database,
    *,
    as_of: date,
    horizon_weeks: int = 8,
    history_weeks: int = 26,
    window: int = 8,
) -> list[Row]:
    """Every active component ranked by forecast stock-out risk."""
    return _risk_rows(
        db, as_of=as_of, horizon_weeks=horizon_weeks, history_weeks=history_weeks, window=window
    )


def purchase_recommendations(
    db: Database,
    *,
    as_of: date,
    horizon_weeks: int = 8,
    history_weeks: int = 26,
    window: int = 8,
) -> list[Row]:
    """Sized purchase suggestions where forecast or reorder point bites.

    ``order_by`` is the latest order date that still lands stock
    inside the horizon at the best supplier's lead time; when lead
    time exceeds the horizon that date is today -- order now or
    accept the gap. No supplier price means the cost is ``None``,
    never invented.
    """
    rows = _risk_rows(
        db, as_of=as_of, horizon_weeks=horizon_weeks, history_weeks=history_weeks, window=window
    )
    recommendations: list[Row] = []
    for row in rows:
        needed = max(int(row["shortfall_quantity"]), int(row["reorder_shortfall_quantity"]))
        if needed <= 0:
            continue
        suggested = needed
        if row["minimum_order_quantity"] is not None:
            suggested = max(suggested, int(row["minimum_order_quantity"]))
        lead_days = int(row["lead_days"]) if row["lead_days"] is not None else None
        if lead_days is None:
            order_by = None
        else:
            slack_days = horizon_weeks * 7 - lead_days
            order_by = (as_of + timedelta(days=max(0, slack_days))).isoformat()
        recommendations.append(
            {
                "sku": row["sku"],
                "component_name": row["component_name"],
                "risk": row["risk"],
                "forecast_peak_units": row["forecast_peak_units"],
                "fleet_units": row["fleet_units"],
                "available": row["available"],
                "on_order": row["on_order"],
                "reorder_point": row["reorder_point"],
                "needed_quantity": needed,
                "suggested_quantity": suggested,
                "supplier_id": row["supplier_id"],
                "supplier_name": row["supplier_name"],
                "unit_price_cents": row["unit_price_cents"],
                "lead_days": lead_days,
                "minimum_order_quantity": row["minimum_order_quantity"],
                "estimated_cost_cents": (
                    suggested * int(row["unit_price_cents"])
                    if row["unit_price_cents"] is not None
                    else None
                ),
                "order_by": order_by,
            }
        )
    return recommendations


def backtest(
    db: Database,
    *,
    sku: str,
    as_of: date,
    holdout_weeks: int = 8,
    history_weeks: int = 34,
    window: int = 8,
) -> Row:
    """Hold out the last weeks, forecast them, and score honestly.

    MAPE is in basis points over holdout weeks with non-zero actual
    demand (a percentage of zero is meaningless; those weeks are
    counted separately). Bias is mean signed error in units: positive
    means the model over-forecast. Interval coverage is the share of
    holdout weeks whose actual fell inside the forecast interval.
    """
    require_positive_int(holdout_weeks, field="holdout weeks")
    if history_weeks <= holdout_weeks:
        raise ValidationError(
            "history weeks must exceed holdout weeks", code="forecast_backtest_window"
        )
    history = demand_history(db, sku=sku, as_of=as_of, weeks=history_weeks)
    starts = [date.fromisoformat(str(row["week_start"])) for row in history["weeks"]]
    values = [int(row["units_out"]) for row in history["weeks"]]
    train_starts, train_values = starts[:-holdout_weeks], values[:-holdout_weeks]
    holdout_starts, actuals = starts[-holdout_weeks:], values[-holdout_weeks:]
    forecast = forecast_series(train_starts, train_values, holdout_starts, window=window)
    errors = [week.point - actual for week, actual in zip(forecast, actuals, strict=True)]
    scored = [
        abs(error) / actual for error, actual in zip(errors, actuals, strict=True) if actual > 0
    ]
    mape_bp: int | None = None
    if scored:
        exact = sum(scored, Fraction(0)) / len(scored) * 10_000
        mape_bp = (2 * exact.numerator + exact.denominator) // (2 * exact.denominator)
    covered = sum(
        1
        for week, actual in zip(forecast, actuals, strict=True)
        if week.lower <= actual <= week.upper
    )
    return {
        "sku": history["sku"],
        "as_of": as_of.isoformat(),
        "holdout_weeks": holdout_weeks,
        "train_weeks": len(train_values),
        "mape_basis_points": mape_bp,
        "mape_scored_weeks": len(scored),
        "zero_actual_weeks": holdout_weeks - len(scored),
        "bias_units": decimal_text(sum(errors, Fraction(0)) / len(errors)),
        "mean_absolute_error_units": decimal_text(
            sum((abs(error) for error in errors), Fraction(0)) / len(errors)
        ),
        "interval_coverage_basis_points": basis_points(covered, holdout_weeks),
        "weeks": [
            {
                "week_start": week.week_start.isoformat(),
                "actual_units": actual,
                "forecast_units": decimal_text(week.point),
                "lower_units": decimal_text(week.lower),
                "upper_units": decimal_text(week.upper),
            }
            for week, actual in zip(forecast, actuals, strict=True)
        ],
    }


def forecast_summary(
    db: Database,
    *,
    as_of: date,
    horizon_weeks: int = 8,
    history_weeks: int = 26,
    window: int = 8,
) -> Row:
    """Catalogue-wide forecast: totals by category, riskiest first.

    Category demand is the sum of its components' weekly units-out,
    forecast as one series, so a category total is a forecast of the
    category rather than a sum of rounded component forecasts.
    """
    rows = _risk_rows(
        db, as_of=as_of, horizon_weeks=horizon_weeks, history_weeks=history_weeks, window=window
    )
    starts = _history_weeks(as_of, history_weeks)
    future = [week_start(as_of) + timedelta(weeks=offset) for offset in range(horizon_weeks)]
    with db.read() as conn:
        demand = demand_by_component(conn, starts)
        categories = {
            int(row["component_id"]): str(row["category"]) for row in fetch_all_categories(conn)
        }
    by_category: dict[str, list[int]] = {}
    for position in rows:
        category = categories.get(int(position["component_id"]), "uncategorised")
        series = demand.get(int(position["component_id"]), [0] * history_weeks)
        total = by_category.setdefault(category, [0] * history_weeks)
        for index, units in enumerate(series):
            total[index] += units
    category_rows = []
    for category in sorted(by_category):
        forecast = forecast_series(starts, by_category[category], future, window=window)
        peak = max(week.point for week in forecast)
        category_rows.append(
            {
                "category": category,
                "forecast_peak_units": decimal_text(peak),
                "forecast_peak_units_ceil": ceil_units(peak),
            }
        )
    return {
        "as_of": as_of.isoformat(),
        "horizon_weeks": horizon_weeks,
        "components": [
            {
                "sku": row["sku"],
                "risk": row["risk"],
                "forecast_peak_units": row["forecast_peak_units"],
                "fleet_units": row["fleet_units"],
                "shortfall_quantity": row["shortfall_quantity"],
            }
            for row in rows
        ],
        "categories": category_rows,
        "high_risk_count": sum(1 for row in rows if row["risk"] == "high"),
        "total_shortfall_quantity": sum(int(row["shortfall_quantity"]) for row in rows),
    }


def fetch_all_categories(conn: sqlite3.Connection) -> list[Row]:
    return fetch_all(conn, "SELECT id AS component_id, category FROM components")
