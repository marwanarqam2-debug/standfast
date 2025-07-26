"""Round-27 JSON-RPC methods: weather, subcontractor depth, disposal.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.disposal import (
    create_lot,
    get_lot,
    list_lots,
    open_lot,
    record_bid,
)
from standfast.disposal_award import award_lot, disposal_ageing, disposal_report, settle_lot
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

m = bind_service

ROUND27_METHODS: MethodTable = {
    "weather.list": m(list_weather, "weather records"),
    "weather.get": m(get_weather, "one weather record", rename={"weather_id": "id"}),
    "weather.for_date": m(weather_for_date, "applicable record for a date (unknown is not safe)"),
    "weather.record": m(record_weather, "record an observation or forecast (supersedes active)"),
    "weather.risk": m(job_weather_risk, "scheduled jobs with derived weather risk"),
    "weather.postpone": m(postponement_suggestion, "suggest a later clear date for an at-risk job"),
    "weather.coverage": m(weather_coverage, "forecast coverage and gaps"),
    "subcontractor.rates": m(list_rates, "framework rates"),
    "subcontractor.rate_lookup": m(rate_lookup, "framework rate covering a date"),
    "subcontractor.rate_add": m(add_rate, "add a framework rate"),
    "subcontractor.rate_expiry": m(rate_expiry_report, "framework rates expiring or expired"),
    "subcontractor.capacity": m(capacity_calendar, "capacity calendar beside issued work"),
    "subcontractor.capacity_set": m(set_capacity, "state crews available on a date"),
    "subcontractor.scorecard": m(
        subcontractor_scorecard,
        "performance scorecard for one firm",
        rename={"subcontractor_id": "id"},
    ),
    "subcontractor.preferred": m(preferred_suppliers, "preferred suppliers ranked by score"),
    "disposal.list": m(list_lots, "disposal lots"),
    "disposal.get": m(get_lot, "one lot with items and bids", rename={"lot_id": "id"}),
    "disposal.report": m(disposal_report, "proceeds and gain/loss by status"),
    "disposal.ageing": m(disposal_ageing, "open lots past close, awarded awaiting settlement"),
    "disposal.create": m(create_lot, "create a draft disposal lot"),
    "disposal.open": m(open_lot, "open a lot for bids", rename={"lot_id": "id"}),
    "disposal.bid": m(record_bid, "record a bid (must beat the highest)", rename={"lot_id": "id"}),
    "disposal.award": m(
        award_lot, "award to the highest bid (segregated)", rename={"lot_id": "id"}
    ),
    "disposal.settle": m(settle_lot, "record settlement money received", rename={"lot_id": "id"}),
}
