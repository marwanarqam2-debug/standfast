"""CLI commands for customer credit scoring."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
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

_REPORTS: tuple[CommandSpec, ...] = (
    ("credit-watchlist", "customers to watch: low score, overdue, near limit", (_AS_OF,)),
    ("credit-bands", "latest snapshot per customer counted by band", ()),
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
}


register, register_reports, dispatch = cli_module(
    groups=(("credit", "customer credit scoring", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
