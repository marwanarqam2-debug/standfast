"""CLI commands for yard-to-yard transfer orders."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import date_or_today
from standfast.errors import ValidationError
from standfast.store import Database
from standfast.transfer_reports import (
    create_fulfilment_transfers,
    hire_fulfilment_plan,
    transfer_ageing,
    yard_stock_summary,
)
from standfast.transfers import (
    cancel_transfer,
    create_transfer,
    declare_transfer_variance,
    dispatch_transfer,
    get_transfer,
    list_transfers,
    receive_transfer,
)

NOT_HANDLED = object()


def _parse_line(value: str) -> tuple[str, int, int, str]:
    """``SKU:LOCATION_ID:QUANTITY[:POOL]`` transfer line shorthand."""
    parts = value.split(":")
    if len(parts) not in (3, 4) or not parts[0].strip():
        raise ValidationError(
            f"transfer line must be 'SKU:LOCATION_ID:QUANTITY[:POOL]': {value!r}",
            code="transfer_line_format_invalid",
        )
    try:
        location_id = int(parts[1])
        quantity = int(parts[2])
    except ValueError:
        raise ValidationError(
            f"transfer line location and quantity must be integers: {value!r}",
            code="transfer_line_format_invalid",
        ) from None
    pool = parts[3].strip() if len(parts) == 4 else "serviceable"
    return parts[0].strip(), location_id, quantity, pool


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    transfer = sub.add_parser("transfer", help="yard-to-yard transfer orders").add_subparsers(
        dest="subcommand", required=True
    )
    create = transfer.add_parser("create", help="plan a transfer (reserves nothing)")
    create.add_argument("--from-yard-id", type=int, required=True)
    create.add_argument("--to-yard-id", type=int, required=True)
    create.add_argument(
        "--line",
        action="append",
        required=True,
        metavar="SKU:LOCATION_ID:QUANTITY[:POOL]",
        help="source shelf line, repeatable; pool serviceable or damaged",
    )
    create.add_argument("--notes")
    for name, help_text in (
        ("dispatch", "pick lines into the in-transit pool"),
        ("show", "show one transfer order with lines"),
    ):
        cmd = transfer.add_parser(name, help=help_text)
        cmd.add_argument("order_id", type=int)
    receive = transfer.add_parser("receive", help="shelve received units")
    receive.add_argument("order_id", type=int)
    receive.add_argument("--line-id", type=int, required=True)
    receive.add_argument("--location-id", type=int, required=True)
    receive.add_argument("--quantity", type=int, required=True)
    variance = transfer.add_parser("variance", help="write off units that never arrive")
    variance.add_argument("order_id", type=int)
    variance.add_argument("--line-id", type=int, required=True)
    variance.add_argument("--quantity", type=int, required=True)
    variance.add_argument("--reason", required=True)
    cancel = transfer.add_parser("cancel", help="cancel a draft order")
    cancel.add_argument("order_id", type=int)
    cancel.add_argument("--reason", required=True)
    listing = transfer.add_parser("list", help="list transfer orders")
    listing.add_argument(
        "--status",
        choices=["draft", "dispatched", "part_received", "received", "cancelled"],
    )
    listing.add_argument("--from-yard-id", type=int)
    listing.add_argument("--to-yard-id", type=int)
    fulfil = transfer.add_parser("fulfil", help="draft transfers fulfilling a hire into one yard")
    fulfil.add_argument("hire_id", type=int)
    fulfil.add_argument("--to-yard-id", type=int, required=True)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    ageing = report.add_parser("transfer-ageing", help="stock still in transit, by age")
    ageing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    report.add_parser("yard-summary", help="shelved units/value and transit per yard")
    fulfilment = report.add_parser("fulfilment", help="how a hire would be fulfilled across yards")
    fulfilment.add_argument("hire_id", type=int)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "transfer":
        if subcommand == "create":
            return create_transfer(
                db,
                actor=actor(args),
                from_yard_id=args.from_yard_id,
                to_yard_id=args.to_yard_id,
                lines=[_parse_line(value) for value in args.line],
                notes=args.notes,
            )
        if subcommand == "dispatch":
            return dispatch_transfer(db, actor=actor(args), order_id=args.order_id)
        if subcommand == "show":
            return get_transfer(db, args.order_id)
        if subcommand == "receive":
            return receive_transfer(
                db,
                actor=actor(args),
                order_id=args.order_id,
                line_id=args.line_id,
                location_id=args.location_id,
                quantity=args.quantity,
            )
        if subcommand == "variance":
            return declare_transfer_variance(
                db,
                actor=actor(args),
                order_id=args.order_id,
                line_id=args.line_id,
                quantity=args.quantity,
                reason=args.reason,
            )
        if subcommand == "cancel":
            return cancel_transfer(
                db, actor=actor(args), order_id=args.order_id, reason=args.reason
            )
        if subcommand == "fulfil":
            return create_fulfilment_transfers(
                db, actor=actor(args), hire_id=args.hire_id, to_yard_id=args.to_yard_id
            )
        if subcommand == "list":
            return list_transfers(
                db,
                status=args.status,
                from_yard_id=args.from_yard_id,
                to_yard_id=args.to_yard_id,
            )
    if command == "report":
        if subcommand == "transfer-ageing":
            return transfer_ageing(db, as_of=date_or_today(args.as_of, "as-of date"))
        if subcommand == "yard-summary":
            return yard_stock_summary(db)
        if subcommand == "fulfilment":
            return hire_fulfilment_plan(db, hire_id=args.hire_id)
    return NOT_HANDLED
