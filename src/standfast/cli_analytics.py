"""CLI analytics reports: revenue, utilisation, commercial.

All range reports take ``--from``/``--to`` (default: 1 January of
the current year to today) and answer in text or JSON like every
other command. Definitions live in the analytics modules and
docs/reporting.md; this module only parses and passes through.
"""

from __future__ import annotations

from collections.abc import Callable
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
from standfast.cli_args import CommandSpec, Handler, bind, cli_module, int_arg

_RANGE = (
    ("--from", {"dest": "date_from", "help": "ISO date (default: 1 Jan this year)"}),
    ("--to", {"dest": "date_to", "help": "ISO date (default: today)"}),
)
_MINUTES = int_arg("--minutes-per-day", default=480)

_REPORTS: tuple[CommandSpec, ...] = (
    ("revenue-monthly", "issued revenue per month", _RANGE),
    ("revenue-categories", "line revenue by component category", _RANGE),
    ("cash-collection", "invoiced vs collected vs outstanding per month", _RANGE),
    ("utilisation-series", "units out per day", _RANGE),
    ("fleet-utilisation", "per-component and per-category utilisation", _RANGE),
    ("profitability", "component revenue versus repair cost", _RANGE),
    ("quote-funnel", "quote outcomes by sent month", _RANGE),
    ("overdue-trends", "overdue hires/invoices at each month end", _RANGE),
    (
        "revenue-customers",
        "revenue per customer, largest first",
        (*_RANGE, int_arg("--limit")),
    ),
    ("crew-utilisation", "booked diary minutes per crew", (*_RANGE, _MINUTES)),
    ("vehicle-utilisation", "booked minutes per vehicle", (*_RANGE, _MINUTES)),
    ("stock-value", "stock at replacement cost by pool/location", ()),
)


def _ranged(fn: Callable[..., Any]) -> Handler:
    """Bind a report whose range defaults to year-start..today."""
    return bind(fn, year_start_dates=("date_from",), today_dates=("date_to",))


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("report", "stock-value"): bind(stock_value_report),
    ("report", "revenue-monthly"): _ranged(revenue_by_month),
    ("report", "revenue-categories"): _ranged(revenue_by_category),
    ("report", "cash-collection"): _ranged(cash_collection_by_month),
    ("report", "utilisation-series"): _ranged(hire_utilisation_series),
    ("report", "fleet-utilisation"): _ranged(fleet_utilisation),
    ("report", "profitability"): _ranged(component_profitability),
    ("report", "quote-funnel"): _ranged(quote_funnel_by_month),
    ("report", "overdue-trends"): _ranged(overdue_trends),
    ("report", "revenue-customers"): _ranged(revenue_by_customer),
    ("report", "crew-utilisation"): _ranged(crew_utilisation),
    ("report", "vehicle-utilisation"): _ranged(vehicle_utilisation),
}

register, register_reports, dispatch = cli_module(
    groups=(),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
