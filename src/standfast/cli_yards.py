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
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    text_arg,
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
    text_arg("--sku", required=True),
    int_arg("--location-id", required=True),
    int_arg("--quantity", required=True),
    _POOL,
)

_YARD_COMMANDS: tuple[CommandSpec, ...] = (
    ("add", "add a yard", (text_arg("--name", required=True), ("--address", {}), ("--notes", {}))),
    (
        "list",
        "list yards with location and stock counts",
        (("--status", {"choices": ["active", "closed"]}),),
    ),
    ("show", "show one yard", (id_arg("yard_id"),)),
    (
        "status",
        "close or reopen a yard",
        (id_arg("yard_id"), ("status", {"choices": ["active", "closed"]})),
    ),
)

_LOCATION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a bay, rack or quarantine area",
        (
            int_arg("--yard-id", required=True),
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
        (int_arg("--yard-id"), ("--status", {"choices": ["active", "blocked", "closed"]})),
    ),
    ("show", "show one location", (id_arg("location_id"),)),
    (
        "status",
        "block, close or reopen a location",
        (id_arg("location_id"), ("status", {"choices": ["active", "blocked", "closed"]})),
    ),
)

_STOCK_COMMANDS: tuple[CommandSpec, ...] = (
    ("put-away", "shelve units at a location", _SHELF_ARGS),
    ("pick", "take units off a shelf", _SHELF_ARGS),
    (
        "move",
        "move units between locations",
        (
            text_arg("--sku", required=True),
            int_arg("--from-location-id", required=True),
            int_arg("--to-location-id", required=True),
            int_arg("--quantity", required=True),
            _POOL,
        ),
    ),
    ("list", "list shelved quantities", (("--sku", {}), int_arg("--location-id"))),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("stock-by-location", "what sits in every yard location", (int_arg("--yard-id"),)),
    ("pick-list", "where to pull a hire's components from", (id_arg("hire_id"),)),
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
    ("yard", "add"): bind(create_yard),
    ("yard", "list"): bind(list_yards),
    ("yard", "show"): bind(get_yard),
    ("yard", "status"): bind(set_yard_status),
    ("location", "add"): bind(create_location, rename={"capacity_units": "capacity"}),
    ("location", "list"): bind(list_locations),
    ("location", "show"): bind(get_location),
    ("location", "status"): bind(set_location_status),
    ("component-location", "put-away"): bind(put_away),
    ("component-location", "pick"): bind(pick),
    ("component-location", "move"): bind(move),
    ("component-location", "list"): bind(list_component_locations),
    ("report", "stock-by-location"): bind(stock_by_location),
    ("report", "pick-list"): bind(pick_list),
    ("report", "reconciliation"): bind(reconciliation_report),
}


dispatch = make_dispatch(_HANDLERS)
