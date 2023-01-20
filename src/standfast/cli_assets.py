"""CLI commands for the fixed asset register."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.asset_reports import (
    book_value_report,
    depreciation_by_month,
    depreciation_forecast,
    disposal_report,
    export_register_csv,
)
from standfast.assets import (
    capitalise_from_receipt,
    create_asset,
    dispose_asset,
    get_asset,
    list_assets,
    run_depreciation,
    run_depreciation_range,
)
from standfast.cli_args import NOT_HANDLED, date_or_today
from standfast.money import parse_money
from standfast.store import Database
from standfast.validate import parse_date


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    asset = sub.add_parser("asset", help="fixed asset register").add_subparsers(
        dest="subcommand", required=True
    )
    create = asset.add_parser("create", help="capitalise an asset")
    create.add_argument(
        "--kind", required=True, choices=["vehicle", "equipment", "component_batch", "other"]
    )
    create.add_argument("--name", required=True)
    create.add_argument("--acquired", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--cost", required=True, help="decimal amount")
    create.add_argument("--residual", default="0", help="decimal amount")
    create.add_argument("--life-months", type=int, required=True)
    create.add_argument(
        "--method", choices=["straight_line", "reducing_balance"], default="straight_line"
    )
    create.add_argument("--reducing-balance-bp", type=int, help="annual rate bp")
    create.add_argument("--vehicle-id", type=int)
    create.add_argument("--component-sku")
    create.add_argument("--quantity", type=int, default=1)
    create.add_argument("--notes")
    show = asset.add_parser("show", help="show an asset with schedule and entries")
    show.add_argument("asset_id", type=int)
    listing = asset.add_parser("list", help="list assets")
    listing.add_argument("--status", choices=["in_service", "disposed"])
    listing.add_argument("--kind", choices=["vehicle", "equipment", "component_batch", "other"])
    run = asset.add_parser("depreciate", help="post one month of depreciation (idempotent)")
    run.add_argument("--period", required=True, help="YYYY-MM")
    depreciate_range = asset.add_parser(
        "depreciate-range", help="catch up depreciation across a period range"
    )
    depreciate_range.add_argument("--from", dest="from_period", required=True)
    depreciate_range.add_argument("--to", dest="to_period", required=True)
    dispose = asset.add_parser("dispose", help="dispose of an asset")
    dispose.add_argument("asset_id", type=int)
    dispose.add_argument("--disposed-on", required=True, help="ISO YYYY-MM-DD")
    dispose.add_argument("--proceeds", required=True, help="decimal amount")
    dispose.add_argument("--reason", required=True)
    capitalise = asset.add_parser(
        "capitalise-receipt", help="capitalise a received batch at purchase cost"
    )
    capitalise.add_argument("receipt_id", type=int)
    capitalise.add_argument("--sku", required=True)
    capitalise.add_argument("--life-months", type=int, required=True)
    capitalise.add_argument("--residual", default="0")
    register_csv = asset.add_parser("register-csv", help="write the register as CSV")
    register_csv.add_argument("--path", required=True)
    register_csv.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    register_csv.add_argument("--overwrite", action="store_true")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    by_month = report.add_parser("depreciation-by-month", help="posted depreciation by month")
    by_month.add_argument("--year", type=int, required=True)
    forecast = report.add_parser("depreciation-forecast", help="scheduled depreciation ahead")
    forecast.add_argument("--from-period", required=True, help="YYYY-MM")
    forecast.add_argument("--months", type=int, default=12)
    book = report.add_parser("book-value", help="net book value by asset kind")
    book.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    disposals = report.add_parser("disposals", help="asset disposals with gain/loss")
    disposals.add_argument("--year", type=int, required=True)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "asset":
        if subcommand == "create":
            return create_asset(
                db,
                actor=actor(args),
                kind=args.kind,
                name=args.name,
                acquired_on=parse_date(args.acquired, field="acquired date"),
                cost_cents=parse_money(args.cost, field="cost"),
                residual_cents=parse_money(args.residual, field="residual"),
                life_months=args.life_months,
                method=args.method,
                reducing_balance_bp=args.reducing_balance_bp,
                vehicle_id=args.vehicle_id,
                component_sku=args.component_sku,
                quantity=args.quantity,
                notes=args.notes,
            )
        if subcommand == "show":
            return get_asset(db, args.asset_id)
        if subcommand == "list":
            return list_assets(db, status=args.status, kind=args.kind)
        if subcommand == "depreciate":
            return run_depreciation(db, actor=actor(args), period=args.period)
        if subcommand == "depreciate-range":
            return run_depreciation_range(
                db,
                actor=actor(args),
                from_period=args.from_period,
                to_period=args.to_period,
            )
        if subcommand == "dispose":
            return dispose_asset(
                db,
                actor=actor(args),
                asset_id=args.asset_id,
                disposed_on=parse_date(args.disposed_on, field="disposal date"),
                proceeds_cents=parse_money(args.proceeds, field="proceeds"),
                reason=args.reason,
            )
        if subcommand == "capitalise-receipt":
            return capitalise_from_receipt(
                db,
                actor=actor(args),
                receipt_id=args.receipt_id,
                sku=args.sku,
                life_months=args.life_months,
                residual_cents=parse_money(args.residual, field="residual"),
            )
        if subcommand == "register-csv":
            return export_register_csv(
                db,
                actor=actor(args),
                path=args.path,
                as_of=date_or_today(args.as_of, "as-of"),
                overwrite=args.overwrite,
            )
    if command == "report" and subcommand == "depreciation-by-month":
        return depreciation_by_month(db, year=args.year)
    if command == "report" and subcommand == "depreciation-forecast":
        return depreciation_forecast(db, from_period=args.from_period, months=args.months)
    if command == "report" and subcommand == "disposals":
        return disposal_report(db, year=args.year)
    if command == "report" and subcommand == "book-value":
        return book_value_report(db, as_of=date_or_today(args.as_of, "as-of"))
    return NOT_HANDLED
