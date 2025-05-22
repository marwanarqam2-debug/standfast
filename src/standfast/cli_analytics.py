"""CLI analytics reports: revenue, utilisation, commercial.

All range reports take ``--from``/``--to`` (default: 1 January of
the current year to today) and answer in text or JSON like every
other command. Definitions live in the analytics modules and
docs/reporting.md; this module only parses and passes through.
"""

from __future__ import annotations

import argparse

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
from standfast.cli_args import Handler, bind, make_dispatch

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


_RANGED = {"year_start_dates": ("date_from",), "today_dates": ("date_to",)}

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("report", "stock-value"): bind(stock_value_report),
    ("report", "revenue-monthly"): bind(revenue_by_month, **_RANGED),
    ("report", "revenue-categories"): bind(revenue_by_category, **_RANGED),
    ("report", "cash-collection"): bind(cash_collection_by_month, **_RANGED),
    ("report", "utilisation-series"): bind(hire_utilisation_series, **_RANGED),
    ("report", "fleet-utilisation"): bind(fleet_utilisation, **_RANGED),
    ("report", "profitability"): bind(component_profitability, **_RANGED),
    ("report", "quote-funnel"): bind(quote_funnel_by_month, **_RANGED),
    ("report", "overdue-trends"): bind(overdue_trends, **_RANGED),
    ("report", "revenue-customers"): bind(revenue_by_customer, **_RANGED),
    ("report", "crew-utilisation"): bind(crew_utilisation, **_RANGED),
    ("report", "vehicle-utilisation"): bind(vehicle_utilisation, **_RANGED),
}

dispatch = make_dispatch(_HANDLERS)
