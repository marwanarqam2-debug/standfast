"""Round-27 JSON-RPC methods: weather, subcontractor depth, disposal.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.api_params import Params, bind_method
from standfast.disposal import (
    create_lot,
    get_lot,
    list_lots,
    open_lot,
    record_bid,
)
from standfast.disposal_award import award_lot, disposal_ageing, disposal_report, settle_lot
from standfast.store import Database
from standfast.subcontractor_capacity import capacity_calendar, set_capacity
from standfast.subcontractor_depth import (
    add_rate,
    list_rates,
    rate_expiry_report,
    rate_lookup,
)
from standfast.subcontractor_scorecard import preferred_suppliers, subcontractor_scorecard
from standfast.weather import get_weather, list_weather, record_weather, weather_for_date
from standfast.weather_reports import job_weather_risk, postponement_suggestion, weather_coverage

Handler = Callable[[Database, Params, str], Any]
m = bind_method

ROUND27_METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "weather.list": m(
        list_weather,
        "weather records",
        params=(
            ("kind", "opt_str"),
            ("status", "opt_str"),
            ("site_id", "opt_int"),
            ("date_from", "opt_date"),
            ("date_to", "opt_date"),
        ),
    ),
    "weather.get": m(get_weather, "one weather record", params=(("!id", "req_int"),)),
    "weather.for_date": m(
        weather_for_date,
        "applicable record for a date (unknown is not safe)",
        params=(("on_date", "req_date"), ("site_id", "opt_int"), ("kind", "str_or:forecast")),
    ),
    "weather.record": m(
        record_weather,
        "record an observation or forecast (supersedes active)",
        mutating=True,
        actor=True,
        params=(
            ("kind", "req_str"),
            ("valid_date", "req_date"),
            ("condition", "req_str"),
            ("wind_kmh", "req_int"),
            ("gust_kmh", "req_int"),
            ("rain_mm", "opt_int_or:0"),
            ("temperature_c", "opt_int"),
            ("site_id", "opt_int"),
            ("source", "str_or:manual"),
            ("notes", "opt_str"),
        ),
    ),
    "weather.risk": m(
        job_weather_risk,
        "scheduled jobs with derived weather risk",
        params=(("date_from", "req_date"), ("date_to", "req_date")),
    ),
    "weather.postpone": m(
        postponement_suggestion,
        "suggest a later clear date for an at-risk job",
        params=(("job_id", "req_int"), ("horizon_days", "opt_int_or:14")),
    ),
    "weather.coverage": m(
        weather_coverage,
        "forecast coverage and gaps",
        params=(("as_of", "req_date"), ("days", "opt_int_or:14")),
    ),
    "subcontractor.rates": m(
        list_rates,
        "framework rates",
        params=(("subcontractor_id", "opt_int"), ("status", "opt_str"), ("rate_kind", "opt_str")),
    ),
    "subcontractor.rate_lookup": m(
        rate_lookup,
        "framework rate covering a date",
        params=(
            ("subcontractor_id", "req_int"),
            ("rate_kind", "req_str"),
            ("on_date", "req_date"),
            ("description", "opt_str"),
        ),
    ),
    "subcontractor.rate_add": m(
        add_rate,
        "add a framework rate",
        mutating=True,
        actor=True,
        params=(
            ("subcontractor_id", "req_int"),
            ("rate_kind", "req_str"),
            ("description", "req_str"),
            ("rate_cents", "req_int"),
            ("valid_from", "req_date"),
            ("valid_to", "opt_date"),
        ),
    ),
    "subcontractor.rate_expiry": m(
        rate_expiry_report,
        "framework rates expiring or expired",
        params=(("as_of", "req_date"), ("within_days", "opt_int_or:30")),
    ),
    "subcontractor.capacity": m(
        capacity_calendar,
        "capacity calendar beside issued work",
        params=(("date_from", "req_date"), ("date_to", "req_date")),
    ),
    "subcontractor.capacity_set": m(
        set_capacity,
        "state crews available on a date",
        mutating=True,
        actor=True,
        params=(
            ("subcontractor_id", "req_int"),
            ("capacity_date", "req_date"),
            ("crews_available", "req_int"),
            ("notes", "opt_str"),
        ),
    ),
    "subcontractor.scorecard": m(
        subcontractor_scorecard,
        "performance scorecard for one firm",
        params=(("!id", "req_int"),),
    ),
    "subcontractor.preferred": m(
        preferred_suppliers,
        "preferred suppliers ranked by score",
        params=(("trade", "opt_str"),),
    ),
    "disposal.list": m(list_lots, "disposal lots", params=(("status", "opt_str"),)),
    "disposal.get": m(get_lot, "one lot with items and bids", params=(("!id", "req_int"),)),
    "disposal.report": m(
        disposal_report, "proceeds and gain/loss by status", params=(("year", "opt_int"),)
    ),
    "disposal.ageing": m(
        disposal_ageing,
        "open lots past close, awarded awaiting settlement",
        params=(("as_of", "req_date"),),
    ),
    "disposal.create": m(
        create_lot,
        "create a draft disposal lot",
        mutating=True,
        actor=True,
        params=(("title", "req_str"), ("reserve_cents", "opt_int_or:0"), ("notes", "opt_str")),
    ),
    "disposal.open": m(
        open_lot,
        "open a lot for bids",
        mutating=True,
        actor=True,
        params=(("id", "req_int:lot_id"), ("opens_on", "req_date"), ("closes_on", "req_date")),
    ),
    "disposal.bid": m(
        record_bid,
        "record a bid (must beat the highest)",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:lot_id"),
            ("bidder_name", "req_str"),
            ("amount_cents", "req_int"),
            ("bid_on", "req_date"),
            ("bidder_email", "opt_str"),
        ),
    ),
    "disposal.award": m(
        award_lot,
        "award to the highest bid (segregated)",
        mutating=True,
        actor=True,
        params=(("id", "req_int:lot_id"), ("awarded_on", "req_date")),
    ),
    "disposal.settle": m(
        settle_lot,
        "record settlement money received",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:lot_id"),
            ("settled_on", "req_date"),
            ("payment_reference", "req_str"),
        ),
    ),
}
