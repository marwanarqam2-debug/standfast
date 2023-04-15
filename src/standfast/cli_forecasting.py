"""CLI commands for demand forecasting and forecast risk."""

from __future__ import annotations

import argparse
from typing import Any

from standfast.cli_args import Handler, date_or_today, make_dispatch
from standfast.forecast_reports import (
    backtest,
    forecast_summary,
    purchase_recommendations,
    stock_out_risk,
)
from standfast.forecasting import demand_history, forecast_component


def _horizon_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    cmd.add_argument("--horizon-weeks", type=int, default=8)
    cmd.add_argument("--history-weeks", type=int, default=26)
    cmd.add_argument("--window-weeks", type=int, default=8)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    forecast = sub.add_parser("forecast", help="demand forecasting").add_subparsers(
        dest="subcommand", required=True
    )
    history = forecast.add_parser("history", help="weekly units-out history for a component")
    history.add_argument("sku")
    history.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    history.add_argument("--weeks", type=int, default=26)
    component = forecast.add_parser("component", help="forecast units-out for a component")
    component.add_argument("sku")
    _horizon_args(component)
    back = forecast.add_parser("backtest", help="holdout accuracy for a component")
    back.add_argument("sku")
    back.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    back.add_argument("--holdout-weeks", type=int, default=8)
    back.add_argument("--history-weeks", type=int, default=34)
    back.add_argument("--window-weeks", type=int, default=8)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    risk = report.add_parser("stock-out-risk", help="forecast peak vs fleet, by component")
    _horizon_args(risk)
    summary = report.add_parser("forecast-summary", help="catalogue forecast by category")
    _horizon_args(summary)
    purchases = report.add_parser(
        "purchase-recommendations", help="sized orders where forecast or reorder point bites"
    )
    _horizon_args(purchases)


def _horizon(db: Any, args: Any, report: Any) -> Any:
    return report(
        db,
        as_of=date_or_today(args.as_of, "as-of"),
        horizon_weeks=args.horizon_weeks,
        history_weeks=args.history_weeks,
        window=args.window_weeks,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("forecast", "history"): lambda db, args, actor: demand_history(
        db, sku=args.sku, as_of=date_or_today(args.as_of, "as-of"), weeks=args.weeks
    ),
    ("forecast", "component"): lambda db, args, actor: forecast_component(
        db,
        sku=args.sku,
        as_of=date_or_today(args.as_of, "as-of"),
        horizon_weeks=args.horizon_weeks,
        history_weeks=args.history_weeks,
        window=args.window_weeks,
    ),
    ("forecast", "backtest"): lambda db, args, actor: backtest(
        db,
        sku=args.sku,
        as_of=date_or_today(args.as_of, "as-of"),
        holdout_weeks=args.holdout_weeks,
        history_weeks=args.history_weeks,
        window=args.window_weeks,
    ),
    ("report", "stock-out-risk"): lambda db, args, actor: _horizon(db, args, stock_out_risk),
    ("report", "forecast-summary"): lambda db, args, actor: _horizon(db, args, forecast_summary),
    ("report", "purchase-recommendations"): lambda db, args, actor: _horizon(
        db, args, purchase_recommendations
    ),
}

dispatch = make_dispatch(_HANDLERS)
