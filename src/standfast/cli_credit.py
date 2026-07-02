"""CLI commands for customer credit scoring and health."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
)
from standfast.credit import (
    apply_recommended_limit,
    credit_band_distribution,
    credit_history,
    credit_trend,
    credit_watchlist,
    score_customer,
    snapshot_all_customers,
    snapshot_credit,
)
from standfast.customer_health import (
    customer_health,
    health_trend,
    health_watchlist,
    snapshot_all_health,
    snapshot_customer_health,
)

_AS_OF = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})

_COMMANDS: tuple[CommandSpec, ...] = (
    ("score", "score a customer from payment behaviour", (id_arg("customer_id"), _AS_OF)),
    (
        "snapshot",
        "persist a score snapshot for the record",
        (id_arg("customer_id"), _AS_OF),
    ),
    ("history", "score snapshot history", (id_arg("customer_id"),)),
    ("trend", "snapshot history with score movement", (id_arg("customer_id"),)),
    (
        "apply-recommended",
        "set the credit limit to the recommended limit, audited",
        (id_arg("customer_id"), _AS_OF),
    ),
    (
        "snapshot-all",
        "snapshot every active customer (monthly review)",
        (_AS_OF,),
    ),
)

_HEALTH_COMMANDS: tuple[CommandSpec, ...] = (
    ("score", "health score with stated components and weights", (id_arg("customer_id"), _AS_OF)),
    (
        "snapshot",
        "freeze one day's health score",
        (id_arg("customer_id"), _AS_OF, ("--replace", {"action": "store_true"})),
    ),
    ("trend", "stored snapshots with exact score deltas", (id_arg("customer_id"),)),
    (
        "snapshot-all",
        "snapshot every non-closed customer",
        (_AS_OF, ("--replace", {"action": "store_true"})),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("credit-watchlist", "customers to watch: low score, overdue, near limit", (_AS_OF,)),
    ("credit-bands", "latest snapshot per customer counted by band", ()),
    (
        "health-watchlist",
        "customers scoring below the threshold, worst first",
        (_AS_OF, int_arg("--below-bp", default=6000)),
    ),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("credit", "score"): bind(score_customer, today_dates=("as_of",)),
    ("credit", "snapshot"): bind(snapshot_credit, today_dates=("as_of",)),
    ("credit", "history"): bind(credit_history),
    ("credit", "trend"): bind(credit_trend),
    ("credit", "apply-recommended"): bind(apply_recommended_limit, today_dates=("as_of",)),
    ("credit", "snapshot-all"): bind(snapshot_all_customers, today_dates=("as_of",)),
    ("report", "credit-bands"): bind(credit_band_distribution),
    ("report", "credit-watchlist"): bind(credit_watchlist, today_dates=("as_of",)),
    ("customer-health", "score"): bind(customer_health, today_dates=("as_of",)),
    ("customer-health", "snapshot"): bind(snapshot_customer_health, today_dates=("as_of",)),
    ("customer-health", "trend"): bind(health_trend),
    ("customer-health", "snapshot-all"): bind(snapshot_all_health, today_dates=("as_of",)),
    ("report", "health-watchlist"): bind(health_watchlist, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("credit", "customer credit scoring", _COMMANDS),
        ("customer-health", "customer health score and snapshots", _HEALTH_COMMANDS),
    ),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
