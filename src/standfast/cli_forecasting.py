"""CLI commands for demand forecasting and forecast risk."""

from __future__ import annotations

from standfast.cli_args import CommandSpec, Handler, as_of_arg, bind, cli_module, int_arg
from standfast.forecast_reports import (
    backtest,
    forecast_summary,
    purchase_recommendations,
    stock_out_risk,
)
from standfast.forecasting import demand_history, forecast_component

_HORIZON = (
    as_of_arg(),
    int_arg("--horizon-weeks", default=8),
    int_arg("--history-weeks", default=26),
    int_arg("--window-weeks", default=8),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "history",
        "weekly units-out history for a component",
        (("sku", {}), as_of_arg(), int_arg("--weeks", default=26)),
    ),
    ("component", "forecast units-out for a component", (("sku", {}), *_HORIZON)),
    (
        "backtest",
        "holdout accuracy for a component",
        (
            ("sku", {}),
            as_of_arg(),
            int_arg("--holdout-weeks", default=8),
            int_arg("--history-weeks", default=34),
            int_arg("--window-weeks", default=8),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("stock-out-risk", "forecast peak vs fleet, by component", _HORIZON),
    ("forecast-summary", "catalogue forecast by category", _HORIZON),
    (
        "purchase-recommendations",
        "sized orders where forecast or reorder point bites",
        _HORIZON,
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("forecast", "history"): bind(demand_history, today_dates=("as_of",)),
    ("forecast", "component"): bind(
        forecast_component, today_dates=("as_of",), rename={"window": "window_weeks"}
    ),
    ("forecast", "backtest"): bind(
        backtest, today_dates=("as_of",), rename={"window": "window_weeks"}
    ),
    ("report", "stock-out-risk"): bind(
        stock_out_risk, today_dates=("as_of",), rename={"window": "window_weeks"}
    ),
    ("report", "forecast-summary"): bind(
        forecast_summary, today_dates=("as_of",), rename={"window": "window_weeks"}
    ),
    ("report", "purchase-recommendations"): bind(
        purchase_recommendations, today_dates=("as_of",), rename={"window": "window_weeks"}
    ),
}
register, register_reports, dispatch = cli_module(
    groups=(("forecast", "demand forecasting", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
