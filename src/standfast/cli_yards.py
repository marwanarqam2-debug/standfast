"""CLI commands for yards, locations and yard stock.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation
here first. Returning :data:`NOT_HANDLED` means the command belongs to
the main CLI. All rules live in the domain services -- this module
only parses arguments and passes them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.analytics.yard import (
    list_component_locations,
    pick_list,
    reconciliation_report,
    stock_by_location,
)
from standfast.cli_args import NOT_HANDLED
from standfast.store import Database
from standfast.yard_stock import move, pick, put_away
from standfast.yards import (
    create_location,
    create_yard,
    get_location,
    get_yard,
    list_locations,
    list_yards,
    set_location_status,
    set_yard_status,
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    yard = sub.add_parser("yard", help="manage yards").add_subparsers(
        dest="subcommand", required=True
    )
    add = yard.add_parser("add", help="add a yard")
    add.add_argument("--name", required=True)
    add.add_argument("--address")
    add.add_argument("--notes")
    listing = yard.add_parser("list", help="list yards with location and stock counts")
    listing.add_argument("--status", choices=["active", "closed"])
    show = yard.add_parser("show", help="show one yard")
    show.add_argument("yard_id", type=int)
    status = yard.add_parser("status", help="close or reopen a yard")
    status.add_argument("yard_id", type=int)
    status.add_argument("status", choices=["active", "closed"])

    location = sub.add_parser("location", help="manage yard locations").add_subparsers(
        dest="subcommand", required=True
    )
    add = location.add_parser("add", help="add a bay, rack or quarantine area")
    add.add_argument("--yard-id", type=int, required=True)
    add.add_argument("--code", required=True, help="location code, e.g. A1 or RACK-3")
    add.add_argument("--kind", default="bay", choices=["bay", "rack", "quarantine"])
    add.add_argument(
        "--capacity",
        type=int,
        default=0,
        help="maximum units stored; 0 means no stated limit",
    )
    add.add_argument("--notes")
    listing = location.add_parser("list", help="list locations with stored units")
    listing.add_argument("--yard-id", type=int)
    listing.add_argument("--status", choices=["active", "blocked", "closed"])
    show = location.add_parser("show", help="show one location")
    show.add_argument("location_id", type=int)
    status = location.add_parser("status", help="block, close or reopen a location")
    status.add_argument("location_id", type=int)
    status.add_argument("status", choices=["active", "blocked", "closed"])

    stock = sub.add_parser(
        "component-location", help="where components are shelved"
    ).add_subparsers(dest="subcommand", required=True)
    for name, help_text in (
        ("put-away", "shelve units at a location"),
        ("pick", "take units off a shelf"),
    ):
        cmd = stock.add_parser(name, help=help_text)
        cmd.add_argument("--sku", required=True)
        cmd.add_argument("--location-id", type=int, required=True)
        cmd.add_argument("--quantity", type=int, required=True)
        cmd.add_argument("--pool", default="serviceable", choices=["serviceable", "damaged"])
    move_cmd = stock.add_parser("move", help="move units between locations")
    move_cmd.add_argument("--sku", required=True)
    move_cmd.add_argument("--from-location-id", type=int, required=True)
    move_cmd.add_argument("--to-location-id", type=int, required=True)
    move_cmd.add_argument("--quantity", type=int, required=True)
    move_cmd.add_argument("--pool", default="serviceable", choices=["serviceable", "damaged"])
    listing = stock.add_parser("list", help="list shelved quantities")
    listing.add_argument("--sku")
    listing.add_argument("--location-id", type=int)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    by_location = report.add_parser("stock-by-location", help="what sits in every yard location")
    by_location.add_argument("--yard-id", type=int)
    pick_cmd = report.add_parser("pick-list", help="where to pull a hire's components from")
    pick_cmd.add_argument("hire_id", type=int)
    reconciliation = report.add_parser(
        "reconciliation", help="located quantities against the stock pools"
    )
    reconciliation.add_argument("--sku")
    reconciliation.add_argument(
        "--discrepancies-only",
        action="store_true",
        help="only rows that do not reconcile",
    )


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "yard":
        if subcommand == "add":
            return create_yard(
                db, actor=actor(args), name=args.name, address=args.address, notes=args.notes
            )
        if subcommand == "list":
            return list_yards(db, status=args.status)
        if subcommand == "show":
            return get_yard(db, args.yard_id)
        if subcommand == "status":
            return set_yard_status(db, actor=actor(args), yard_id=args.yard_id, status=args.status)

    if command == "location":
        if subcommand == "add":
            return create_location(
                db,
                actor=actor(args),
                yard_id=args.yard_id,
                code=args.code,
                kind=args.kind,
                capacity_units=args.capacity,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_locations(db, yard_id=args.yard_id, status=args.status)
        if subcommand == "show":
            return get_location(db, args.location_id)
        if subcommand == "status":
            return set_location_status(
                db, actor=actor(args), location_id=args.location_id, status=args.status
            )

    if command == "component-location":
        if subcommand == "put-away":
            return put_away(
                db,
                actor=actor(args),
                sku=args.sku,
                location_id=args.location_id,
                quantity=args.quantity,
                pool=args.pool,
            )
        if subcommand == "pick":
            return pick(
                db,
                actor=actor(args),
                sku=args.sku,
                location_id=args.location_id,
                quantity=args.quantity,
                pool=args.pool,
            )
        if subcommand == "move":
            return move(
                db,
                actor=actor(args),
                sku=args.sku,
                from_location_id=args.from_location_id,
                to_location_id=args.to_location_id,
                quantity=args.quantity,
                pool=args.pool,
            )
        if subcommand == "list":
            return list_component_locations(db, sku=args.sku, location_id=args.location_id)

    if command == "report":
        if subcommand == "stock-by-location":
            return stock_by_location(db, yard_id=args.yard_id)
        if subcommand == "pick-list":
            return pick_list(db, hire_id=args.hire_id)
        if subcommand == "reconciliation":
            return reconciliation_report(
                db, sku=args.sku, discrepancies_only=args.discrepancies_only
            )

    return NOT_HANDLED
