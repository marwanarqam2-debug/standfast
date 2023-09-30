"""CLI commands for yards, locations and yard stock.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation
here first. Returning :data:`NOT_HANDLED` means the command belongs to
the main CLI. All rules live in the domain services -- this module
only parses arguments and passes them through.
"""

from __future__ import annotations

import argparse

from standfast.analytics.yard import (
    list_component_locations,
    pick_list,
    reconciliation_report,
    stock_by_location,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
)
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

_POOL = ("--pool", {"default": "serviceable", "choices": ["serviceable", "damaged"]})
_SHELF_ARGS = (
    ("--sku", {"required": True}),
    ("--location-id", {"type": int, "required": True}),
    ("--quantity", {"type": int, "required": True}),
    _POOL,
)

_YARD_COMMANDS: tuple[CommandSpec, ...] = (
    ("add", "add a yard", (("--name", {"required": True}), ("--address", {}), ("--notes", {}))),
    (
        "list",
        "list yards with location and stock counts",
        (("--status", {"choices": ["active", "closed"]}),),
    ),
    ("show", "show one yard", (("yard_id", {"type": int}),)),
    (
        "status",
        "close or reopen a yard",
        (("yard_id", {"type": int}), ("status", {"choices": ["active", "closed"]})),
    ),
)

_LOCATION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a bay, rack or quarantine area",
        (
            ("--yard-id", {"type": int, "required": True}),
            ("--code", {"required": True, "help": "location code, e.g. A1 or RACK-3"}),
            ("--kind", {"default": "bay", "choices": ["bay", "rack", "quarantine"]}),
            (
                "--capacity",
                {
                    "type": int,
                    "default": 0,
                    "help": "maximum units stored; 0 means no stated limit",
                },
            ),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list locations with stored units",
        (("--yard-id", {"type": int}), ("--status", {"choices": ["active", "blocked", "closed"]})),
    ),
    ("show", "show one location", (("location_id", {"type": int}),)),
    (
        "status",
        "block, close or reopen a location",
        (("location_id", {"type": int}), ("status", {"choices": ["active", "blocked", "closed"]})),
    ),
)

_STOCK_COMMANDS: tuple[CommandSpec, ...] = (
    ("put-away", "shelve units at a location", _SHELF_ARGS),
    ("pick", "take units off a shelf", _SHELF_ARGS),
    (
        "move",
        "move units between locations",
        (
            ("--sku", {"required": True}),
            ("--from-location-id", {"type": int, "required": True}),
            ("--to-location-id", {"type": int, "required": True}),
            ("--quantity", {"type": int, "required": True}),
            _POOL,
        ),
    ),
    ("list", "list shelved quantities", (("--sku", {}), ("--location-id", {"type": int}))),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("stock-by-location", "what sits in every yard location", (("--yard-id", {"type": int}),)),
    ("pick-list", "where to pull a hire's components from", (("hire_id", {"type": int}),)),
    (
        "reconciliation",
        "located quantities against the stock pools",
        (
            ("--sku", {}),
            (
                "--discrepancies-only",
                {"action": "store_true", "help": "only rows that do not reconcile"},
            ),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "yard", "manage yards", _YARD_COMMANDS)
    add_group(sub, "location", "manage yard locations", _LOCATION_COMMANDS)
    add_group(sub, "component-location", "where components are shelved", _STOCK_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("yard", "add"): lambda db, args, actor: create_yard(
        db, actor=actor(args), name=args.name, address=args.address, notes=args.notes
    ),
    ("yard", "list"): lambda db, args, actor: list_yards(db, status=args.status),
    ("yard", "show"): lambda db, args, actor: get_yard(db, args.yard_id),
    ("yard", "status"): lambda db, args, actor: set_yard_status(
        db, actor=actor(args), yard_id=args.yard_id, status=args.status
    ),
    ("location", "add"): lambda db, args, actor: create_location(
        db,
        actor=actor(args),
        yard_id=args.yard_id,
        code=args.code,
        kind=args.kind,
        capacity_units=args.capacity,
        notes=args.notes,
    ),
    ("location", "list"): lambda db, args, actor: list_locations(
        db, yard_id=args.yard_id, status=args.status
    ),
    ("location", "show"): lambda db, args, actor: get_location(db, args.location_id),
    ("location", "status"): lambda db, args, actor: set_location_status(
        db, actor=actor(args), location_id=args.location_id, status=args.status
    ),
    ("component-location", "put-away"): lambda db, args, actor: put_away(
        db,
        actor=actor(args),
        sku=args.sku,
        location_id=args.location_id,
        quantity=args.quantity,
        pool=args.pool,
    ),
    ("component-location", "pick"): lambda db, args, actor: pick(
        db,
        actor=actor(args),
        sku=args.sku,
        location_id=args.location_id,
        quantity=args.quantity,
        pool=args.pool,
    ),
    ("component-location", "move"): lambda db, args, actor: move(
        db,
        actor=actor(args),
        sku=args.sku,
        from_location_id=args.from_location_id,
        to_location_id=args.to_location_id,
        quantity=args.quantity,
        pool=args.pool,
    ),
    ("component-location", "list"): lambda db, args, actor: list_component_locations(
        db, sku=args.sku, location_id=args.location_id
    ),
    ("report", "stock-by-location"): lambda db, args, actor: stock_by_location(
        db, yard_id=args.yard_id
    ),
    ("report", "pick-list"): lambda db, args, actor: pick_list(db, hire_id=args.hire_id),
    ("report", "reconciliation"): lambda db, args, actor: reconciliation_report(
        db, sku=args.sku, discrepancies_only=args.discrepancies_only
    ),
}


dispatch = make_dispatch(_HANDLERS)
