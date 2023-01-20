"""CLI commands for stocktakes.

The counter is the ``--actor`` on ``count``/``recount`` and the
approver is the ``--actor`` on ``approve``; the service refuses an
approver who counted or submitted, so the two steps are naturally
run by different people with different actor names.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import NOT_HANDLED
from standfast.money import parse_money
from standfast.stocktake import (
    STOCKTAKE_STATUSES,
    count_sheet,
    create_stocktake,
    get_stocktake,
    list_stocktakes,
    record_count,
)
from standfast.stocktake_approval import approve_stocktake, variance_report
from standfast.stocktake_lifecycle import (
    cancel_stocktake,
    pending_recounts,
    record_recount,
    submit_stocktake,
)
from standfast.store import Database
from standfast.yard_stock import CONDITION_POOLS


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    stocktake = sub.add_parser(
        "stocktake", help="count yard stock against the system"
    ).add_subparsers(dest="subcommand", required=True)
    create = stocktake.add_parser(
        "create", help="open a stocktake (one location, one yard, or every yard)"
    )
    create.add_argument("--yard-id", type=int, help="count a whole yard")
    create.add_argument("--location-id", type=int, help="count one location")
    create.add_argument(
        "--blind", action="store_true", help="hide expected quantities on the count sheet"
    )
    create.add_argument(
        "--recount-threshold-units",
        type=int,
        default=10,
        help="variance units at or beyond which a recount is required (0 = any variance)",
    )
    create.add_argument(
        "--recount-threshold-value",
        help="variance value at replacement cost that requires a recount, e.g. 250.00",
    )
    create.add_argument("--notes")
    listing = stocktake.add_parser("list", help="list stocktakes")
    listing.add_argument("--status", choices=list(STOCKTAKE_STATUSES))
    show = stocktake.add_parser("show", help="one stocktake with lines and variances")
    show.add_argument("stocktake_id", type=int)
    sheet = stocktake.add_parser("sheet", help="the count sheet (blind counts hide expected)")
    sheet.add_argument("stocktake_id", type=int)
    count = stocktake.add_parser("count", help="record a counted quantity (actor = counter)")
    count.add_argument("stocktake_id", type=int)
    count.add_argument("--sku", required=True)
    count.add_argument("--location-id", type=int, required=True)
    count.add_argument("--quantity", type=int, required=True)
    count.add_argument("--pool", choices=list(CONDITION_POOLS), default="serviceable")
    submit = stocktake.add_parser(
        "submit", help="submit for review; large variances flag for recount"
    )
    submit.add_argument("stocktake_id", type=int)
    recounts = stocktake.add_parser("recounts", help="lines awaiting a recount")
    recounts.add_argument("stocktake_id", type=int)
    recount = stocktake.add_parser("recount", help="recount one flagged line (second counter)")
    recount.add_argument("stocktake_id", type=int)
    recount.add_argument("line_id", type=int)
    recount.add_argument("--quantity", type=int, required=True)
    variance = stocktake.add_parser("variance", help="variance report valued at replacement cost")
    variance.add_argument("stocktake_id", type=int)
    approve = stocktake.add_parser(
        "approve", help="approve and apply adjustments (approver must not have counted)"
    )
    approve.add_argument("stocktake_id", type=int)
    cancel = stocktake.add_parser("cancel", help="cancel a live stocktake with a reason")
    cancel.add_argument("stocktake_id", type=int)
    cancel.add_argument("--reason", required=True)


def dispatch(db: Database, args: argparse.Namespace, actor: Callable[[Any], str]) -> Any:
    if args.command != "stocktake":
        return NOT_HANDLED
    if args.subcommand == "create":
        return create_stocktake(
            db,
            actor=actor(args),
            yard_id=args.yard_id,
            location_id=args.location_id,
            blind_count=args.blind,
            recount_threshold_units=args.recount_threshold_units,
            recount_threshold_value_cents=(
                parse_money(args.recount_threshold_value, field="recount threshold value")
                if args.recount_threshold_value is not None
                else 0
            ),
            notes=args.notes,
        )
    if args.subcommand == "list":
        return list_stocktakes(db, status=args.status)
    if args.subcommand == "show":
        return get_stocktake(db, args.stocktake_id)
    if args.subcommand == "sheet":
        return count_sheet(db, args.stocktake_id)
    if args.subcommand == "count":
        return record_count(
            db,
            actor=actor(args),
            stocktake_id=args.stocktake_id,
            sku=args.sku,
            location_id=args.location_id,
            quantity=args.quantity,
            pool=args.pool,
        )
    if args.subcommand == "submit":
        return submit_stocktake(db, actor=actor(args), stocktake_id=args.stocktake_id)
    if args.subcommand == "recounts":
        return pending_recounts(db, args.stocktake_id)
    if args.subcommand == "recount":
        return record_recount(
            db,
            actor=actor(args),
            stocktake_id=args.stocktake_id,
            line_id=args.line_id,
            quantity=args.quantity,
        )
    if args.subcommand == "variance":
        return variance_report(db, args.stocktake_id)
    if args.subcommand == "approve":
        return approve_stocktake(db, actor=actor(args), stocktake_id=args.stocktake_id)
    if args.subcommand == "cancel":
        return cancel_stocktake(
            db, actor=actor(args), stocktake_id=args.stocktake_id, reason=args.reason
        )
    return NOT_HANDLED
