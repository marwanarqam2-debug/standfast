"""CLI analytics reports: revenue, utilisation, commercial.

All range reports take ``--from``/``--to`` (default: 1 January of
the current year to today) and answer in text or JSON like every
other command. Definitions live in the analytics modules and
docs/reporting.md; this module only parses and passes through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.analytics.commercial import (
    component_profitability,
    overdue_trends,
    quote_funnel_by_month,
    stock_value_report,
)
from standfast.analytics.revenue import (
    cash_collection_by_month,
    revenue_by_category,
    revenue_by_customer,
    revenue_by_month,
)
from standfast.analytics.utilisation import (
    crew_utilisation,
    fleet_utilisation,
    hire_utilisation_series,
    vehicle_utilisation,
)
from standfast.cli_args import optional_date
from standfast.store import Database

NOT_HANDLED = object()

_RANGE_REPORTS = (
    ("revenue-monthly", "issued revenue per month"),
    ("revenue-categories", "line revenue by component category"),
    ("cash-collection", "invoiced vs collected vs outstanding per month"),
    ("utilisation-series", "units out per day"),
    ("fleet-utilisation", "per-component and per-category utilisation"),
    ("profitability", "component revenue versus repair cost"),
    ("quote-funnel", "quote outcomes by sent month"),
    ("overdue-trends", "overdue hires/invoices at each month end"),
)


def _range_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--from", dest="date_from", help="ISO date (default: 1 Jan this year)")
    parser.add_argument("--to", dest="date_to", help="ISO date (default: today)")


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    del sub  # analytics live under `report`, registered below


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    for name, help_text in _RANGE_REPORTS:
        _range_arguments(report.add_parser(name, help=help_text))
    customers = report.add_parser("revenue-customers", help="revenue per customer, largest first")
    _range_arguments(customers)
    customers.add_argument("--limit", type=int, help="keep only the top N customers")
    for name, help_text in (
        ("crew-utilisation", "booked diary minutes per crew"),
        ("vehicle-utilisation", "booked minutes per vehicle"),
    ):
        parser = report.add_parser(name, help=help_text)
        _range_arguments(parser)
        parser.add_argument(
            "--minutes-per-day",
            type=int,
            default=480,
            help="capacity minutes per weekday (default: 480)",
        )
    report.add_parser("stock-value", help="stock at replacement cost by pool/location")


def _range(args: argparse.Namespace) -> tuple[date, date]:
    today = date.today()
    return (
        optional_date(args.date_from, "from date") or date(today.year, 1, 1),
        optional_date(args.date_to, "to date") or today,
    )


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    del actor  # analytics are reads
    if args.command != "report":
        return NOT_HANDLED
    subcommand = getattr(args, "subcommand", None)
    if subcommand == "stock-value":
        return stock_value_report(db)
    handlers = {
        "revenue-monthly": revenue_by_month,
        "revenue-categories": revenue_by_category,
        "cash-collection": cash_collection_by_month,
        "utilisation-series": hire_utilisation_series,
        "fleet-utilisation": fleet_utilisation,
        "profitability": component_profitability,
        "quote-funnel": quote_funnel_by_month,
        "overdue-trends": overdue_trends,
    }
    if subcommand in handlers:
        date_from, date_to = _range(args)
        return handlers[subcommand](db, date_from=date_from, date_to=date_to)
    if subcommand == "revenue-customers":
        date_from, date_to = _range(args)
        return revenue_by_customer(db, date_from=date_from, date_to=date_to, limit=args.limit)
    if subcommand in ("crew-utilisation", "vehicle-utilisation"):
        date_from, date_to = _range(args)
        handler = crew_utilisation if subcommand == "crew-utilisation" else vehicle_utilisation
        return handler(
            db,
            date_from=date_from,
            date_to=date_to,
            minutes_per_day=args.minutes_per_day,
        )
    return NOT_HANDLED
