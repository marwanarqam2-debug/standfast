"""API methods for insurance renewals and customer health."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.customer_health import (
    customer_health,
    health_trend,
    health_watchlist,
    snapshot_all_health,
    snapshot_customer_health,
)
from standfast.renewal_reports import (
    renewal_ageing,
    renewal_quote_comparison,
    renewal_summary,
)
from standfast.renewals import (
    accept_renewal_quote,
    add_renewal_quote,
    cancel_renewal_case,
    decline_renewal_case,
    expiring_without_case,
    get_renewal_case,
    lapse_renewal_case,
    list_renewal_cases,
    open_renewal_case,
)

m = bind_service

RENEWAL_METHODS: MethodTable = {
    "renewal.open": m(open_renewal_case, "open a renewal case for a live policy"),
    "renewal.list": m(list_renewal_cases, "renewal cases by status or policy"),
    "renewal.get": m(get_renewal_case, "one case with its quotes"),
    "renewal.quote": m(add_renewal_quote, "record a quote starting after expiry"),
    "renewal.compare": m(
        renewal_quote_comparison, "quotes against the expiring policy, exact deltas"
    ),
    "renewal.accept": m(
        accept_renewal_quote,
        "segregated accept creating the successor policy atomically",
    ),
    "renewal.decline": m(decline_renewal_case, "decline an open case with a reason"),
    "renewal.lapse": m(lapse_renewal_case, "record a lapse on or after the due date"),
    "renewal.cancel": m(cancel_renewal_case, "cancel an open case with a reason"),
    "renewal.expiring": m(expiring_without_case, "policies expiring with no case or successor"),
    "renewal.ageing": m(renewal_ageing, "open cases worst first"),
    "renewal.summary": m(renewal_summary, "renewal summary with premium movement"),
    "health.score": m(customer_health, "exact customer health score and band"),
    "health.watchlist": m(health_watchlist, "customers below the stable band"),
    "health.snapshot": m(snapshot_customer_health, "freeze one customer's score"),
    "health.snapshot_all": m(snapshot_all_health, "freeze every live customer's score"),
    "health.trend": m(health_trend, "snapshot history with exact deltas"),
}
