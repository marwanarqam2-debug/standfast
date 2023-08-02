"""CLI commands for customer credit scoring."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
from standfast.credit import (
    credit_history,
    credit_watchlist,
    score_customer,
    snapshot_credit,
)

_AS_OF = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})

_COMMANDS: tuple[CommandSpec, ...] = (
    ("score", "score a customer from payment behaviour", (("customer_id", {"type": int}), _AS_OF)),
    (
        "snapshot",
        "persist a score snapshot for the record",
        (("customer_id", {"type": int}), _AS_OF),
    ),
    ("history", "score snapshot history", (("customer_id", {"type": int}),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("credit-watchlist", "customers to watch: low score, overdue, near limit", (_AS_OF,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "credit", "customer credit scoring", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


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
    ("report", "credit-watchlist"): lambda db, args, actor: credit_watchlist(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
