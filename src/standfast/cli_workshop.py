"""CLI commands for workshop repair orders and their reports.

All rules live in the domain services; this module only parses
arguments -- decimal money and ISO dates at the edge -- and passes
them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.money import parse_money
from standfast.store import Database
from standfast.validate import parse_date
from standfast.workshop import (
    await_parts,
    cancel_repair_order,
    get_repair_order,
    list_repair_orders,
    raise_repair_order,
    reprioritise_repair_order,
    resume_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order, scrap_repair_order
from standfast.workshop_costing import add_repair_part, log_labour, remove_repair_part
from standfast.workshop_reports import (
    repair_queue,
    repair_vs_replacement,
    turnaround_report,
)

NOT_HANDLED = object()


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    repair = sub.add_parser("repair-order", help="workshop repair orders").add_subparsers(
        dest="subcommand", required=True
    )
    raise_cmd = repair.add_parser("raise", help="raise a repair order from the damaged pool")
    raise_cmd.add_argument("--sku", required=True)
    raise_cmd.add_argument("--quantity", type=int, required=True)
    raise_cmd.add_argument("--fault", required=True, help="what is wrong with the units")
    raise_cmd.add_argument("--source", default="stock", choices=["hire", "inspection", "stock"])
    raise_cmd.add_argument("--hire-id", type=int)
    raise_cmd.add_argument("--inspection-id", type=int)
    raise_cmd.add_argument(
        "--priority", default="normal", choices=["low", "normal", "high", "urgent"]
    )
    raise_cmd.add_argument("--labour-rate", default="0", help="decimal amount per labour hour")
    raise_cmd.add_argument(
        "--from-location-id", type=int, help="quarantine location the units sit in"
    )
    raise_cmd.add_argument("--date", help="raised date, ISO YYYY-MM-DD (default: today)")
    raise_cmd.add_argument("--notes")
    listing = repair.add_parser("list", help="list repair orders")
    listing.add_argument(
        "--status",
        choices=[
            "queued",
            "in_progress",
            "awaiting_parts",
            "completed",
            "scrapped",
            "cancelled",
        ],
    )
    listing.add_argument("--sku")
    show = repair.add_parser("show", help="show one repair order with its parts")
    show.add_argument("repair_order_id", type=int)
    for name, help_text in (
        ("start", "start work on a queued order"),
        ("await-parts", "park an order while parts are sourced"),
        ("resume", "resume an order awaiting parts"),
    ):
        cmd = repair.add_parser(name, help=help_text)
        cmd.add_argument("repair_order_id", type=int)
        if name == "start":
            cmd.add_argument("--date", help="started date (default: today)")
    priority = repair.add_parser("reprioritise", help="change an open order's priority")
    priority.add_argument("repair_order_id", type=int)
    priority.add_argument("priority", choices=["low", "normal", "high", "urgent"])
    cancel = repair.add_parser("cancel", help="cancel an open order")
    cancel.add_argument("repair_order_id", type=int)
    cancel.add_argument("--reason", required=True)
    part = repair.add_parser("add-part", help="consume serviceable stock as a part")
    part.add_argument("repair_order_id", type=int)
    part.add_argument("--sku", required=True)
    part.add_argument("--quantity", type=int, required=True)
    part.add_argument("--unit-cost", help="decimal; default is replacement cost")
    unpart = repair.add_parser("remove-part", help="return an unused part to stock")
    unpart.add_argument("repair_order_id", type=int)
    unpart.add_argument("--sku", required=True)
    labour = repair.add_parser("labour", help="log labour minutes on an order")
    labour.add_argument("repair_order_id", type=int)
    labour.add_argument("--minutes", type=int, required=True)
    labour.add_argument("--labour-rate", help="decimal per hour; reprices all minutes")
    complete = repair.add_parser("complete", help="complete an order as repaired")
    complete.add_argument("repair_order_id", type=int)
    complete.add_argument("--date", help="completed date (default: today)")
    complete.add_argument("--labour-minutes", type=int, default=0)
    complete.add_argument(
        "--to-location-id", type=int, help="shelve repaired units serviceable here"
    )
    scrap = repair.add_parser("scrap", help="scrap the units and write them off")
    scrap.add_argument("repair_order_id", type=int)
    scrap.add_argument("--reason", required=True)
    scrap.add_argument("--date", help="scrapped date (default: today)")
    scrap.add_argument("--labour-minutes", type=int, default=0)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    queue = report.add_parser("repair-queue", help="open repair orders by priority and age")
    queue.add_argument("--as-of", help="ISO date (default: today)")
    turnaround = report.add_parser(
        "repair-turnaround", help="raised-to-completed days for finished repairs"
    )
    turnaround.add_argument("--from", dest="date_from", help="completed on/after this date")
    turnaround.add_argument("--to", dest="date_to", help="completed on/before this date")
    versus = report.add_parser("repair-vs-replacement", help="repair cost against replacement cost")
    versus.add_argument(
        "--only-exceeds", action="store_true", help="only orders at/over replacement"
    )
    versus.add_argument("--finished-only", action="store_true", help="exclude open orders")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "repair-order":
        if subcommand == "raise":
            return raise_repair_order(
                db,
                actor=actor(args),
                sku=args.sku,
                quantity=args.quantity,
                fault_description=args.fault,
                source=args.source,
                source_hire_id=args.hire_id,
                source_inspection_id=args.inspection_id,
                priority=args.priority,
                labour_rate_cents_per_hour=parse_money(args.labour_rate, field="labour rate"),
                from_location_id=args.from_location_id,
                raised_on=parse_date(args.date, field="raised date") if args.date else None,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_repair_orders(db, status=args.status, sku=args.sku)
        if subcommand == "show":
            return get_repair_order(db, args.repair_order_id)
        if subcommand == "start":
            return start_repair_order(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                started_on=parse_date(args.date, field="started date") if args.date else None,
            )
        if subcommand == "await-parts":
            return await_parts(db, actor=actor(args), repair_order_id=args.repair_order_id)
        if subcommand == "resume":
            return resume_repair_order(db, actor=actor(args), repair_order_id=args.repair_order_id)
        if subcommand == "reprioritise":
            return reprioritise_repair_order(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                priority=args.priority,
            )
        if subcommand == "cancel":
            return cancel_repair_order(
                db, actor=actor(args), repair_order_id=args.repair_order_id, reason=args.reason
            )
        if subcommand == "add-part":
            return add_repair_part(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                sku=args.sku,
                quantity=args.quantity,
                unit_cost_cents=(
                    parse_money(args.unit_cost, field="unit cost")
                    if args.unit_cost is not None
                    else None
                ),
            )
        if subcommand == "remove-part":
            return remove_repair_part(
                db, actor=actor(args), repair_order_id=args.repair_order_id, sku=args.sku
            )
        if subcommand == "labour":
            return log_labour(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                minutes=args.minutes,
                rate_cents_per_hour=(
                    parse_money(args.labour_rate, field="labour rate")
                    if args.labour_rate is not None
                    else None
                ),
            )
        if subcommand == "complete":
            return complete_repair_order(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                completed_on=(parse_date(args.date, field="completed date") if args.date else None),
                labour_minutes=args.labour_minutes,
                to_location_id=args.to_location_id,
            )
        if subcommand == "scrap":
            return scrap_repair_order(
                db,
                actor=actor(args),
                repair_order_id=args.repair_order_id,
                reason=args.reason,
                completed_on=(parse_date(args.date, field="scrapped date") if args.date else None),
                labour_minutes=args.labour_minutes,
            )

    if command == "report":
        if subcommand == "repair-queue":
            return repair_queue(
                db,
                as_of=parse_date(args.as_of, field="as-of date") if args.as_of else None,
            )
        if subcommand == "repair-turnaround":
            return turnaround_report(
                db,
                date_from=(
                    parse_date(args.date_from, field="from date") if args.date_from else None
                ),
                date_to=parse_date(args.date_to, field="to date") if args.date_to else None,
            )
        if subcommand == "repair-vs-replacement":
            return repair_vs_replacement(
                db,
                only_exceeds=args.only_exceeds,
                include_open=not args.finished_only,
            )

    return NOT_HANDLED
