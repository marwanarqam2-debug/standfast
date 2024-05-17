"""CLI commands for customer credit scoring."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    cli_module,
    date_or_today,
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
    ("credit", "score"): lambda db, args, actor: score_customer(
        db, args.customer_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("credit", "snapshot"): lambda db, args, actor: snapshot_credit(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        as_of=date_or_today(args.as_of, "as-of"),
    ),
    ("credit", "history"): lambda db, args, actor: credit_history(db, args.customer_id),
    ("credit", "trend"): lambda db, args, actor: credit_trend(db, args.customer_id),
    ("credit", "apply-recommended"): lambda db, args, actor: apply_recommended_limit(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        as_of=date_or_today(args.as_of, "as-of"),
    ),
    ("credit", "snapshot-all"): lambda db, args, actor: snapshot_all_customers(
        db, actor=actor(args), as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "credit-bands"): lambda db, args, actor: credit_band_distribution(db),
    ("report", "credit-watchlist"): lambda db, args, actor: credit_watchlist(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}


register, register_reports, dispatch = cli_module(
    groups=(("credit", "customer credit scoring", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
