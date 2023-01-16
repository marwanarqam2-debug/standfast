"""CLI commands for demand forecasting and forecast risk."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import date_or_today
from standfast.forecast_reports import (
    backtest,
    forecast_summary,
    purchase_recommendations,
    stock_out_risk,
)
from standfast.forecasting import demand_history, forecast_component
from standfast.store import Database

NOT_HANDLED = object()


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


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "forecast":
        as_of = date_or_today(args.as_of, "as-of")
        if subcommand == "history":
            return demand_history(db, sku=args.sku, as_of=as_of, weeks=args.weeks)
        if subcommand == "component":
            return forecast_component(
                db,
                sku=args.sku,
                as_of=as_of,
                horizon_weeks=args.horizon_weeks,
                history_weeks=args.history_weeks,
                window=args.window_weeks,
            )
        if subcommand == "backtest":
            return backtest(
                db,
                sku=args.sku,
                as_of=as_of,
                holdout_weeks=args.holdout_weeks,
                history_weeks=args.history_weeks,
                window=args.window_weeks,
            )
    if command == "report":
        if subcommand == "stock-out-risk":
            return stock_out_risk(
                db,
                as_of=date_or_today(args.as_of, "as-of"),
                horizon_weeks=args.horizon_weeks,
                history_weeks=args.history_weeks,
                window=args.window_weeks,
            )
        if subcommand == "forecast-summary":
            return forecast_summary(
                db,
                as_of=date_or_today(args.as_of, "as-of"),
                horizon_weeks=args.horizon_weeks,
                history_weeks=args.history_weeks,
                window=args.window_weeks,
            )
        if subcommand == "purchase-recommendations":
            return purchase_recommendations(
                db,
                as_of=date_or_today(args.as_of, "as-of"),
                horizon_weeks=args.horizon_weeks,
                history_weeks=args.history_weeks,
                window=args.window_weeks,
            )
    return NOT_HANDLED
