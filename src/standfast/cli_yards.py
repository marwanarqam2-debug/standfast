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

from standfast.store import Database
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

NOT_HANDLED = object()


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

    return NOT_HANDLED
