"""CLI commands for design take-offs, quotes and metrics.

Kept apart from :mod:`standfast.cli` like the operations and invoicing
command modules. The design take-off is pure arithmetic and needs no
database or actor; quote mutations need an actor like every other
write. All rules live in the domain services -- this module only
parses arguments (dimensions as exact decimal text, money as decimal
amounts, tax as basis points) and passes them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.design import LOAD_CLASSES, TIE_PATTERNS, ScaffoldSpec, make_spec, takeoff
from standfast.store import Database

NOT_HANDLED = object()


def _design_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--facade-length", required=True, help="facade length in metres")
    parser.add_argument("--height", required=True, help="scaffold height in metres")
    parser.add_argument("--bay-length", default="2.0", help="nominal bay length in metres")
    parser.add_argument("--lift-height", default="2.0", help="lift height in metres")
    parser.add_argument("--width", default="1.2", help="scaffold width in metres")
    parser.add_argument("--boarded-lifts", type=int, help="boarded lifts (default: every lift)")
    parser.add_argument(
        "--load-class",
        default="medium",
        choices=list(LOAD_CLASSES),
        help="light 75, medium 200, heavy 300 kg/m2",
    )
    parser.add_argument(
        "--tie-pattern", default="alternate_bay_alternate_lift", choices=list(TIE_PATTERNS)
    )


def _spec(args: argparse.Namespace) -> ScaffoldSpec:
    return make_spec(
        facade_length_m=args.facade_length,
        height_m=args.height,
        bay_length_m=args.bay_length,
        lift_height_m=args.lift_height,
        width_m=args.width,
        boarded_lifts=args.boarded_lifts,
        load_class=args.load_class,
        tie_pattern=args.tie_pattern,
    )


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    design = sub.add_parser(
        "design", help="scaffold design take-off (estimating aid)"
    ).add_subparsers(dest="subcommand", required=True)
    takeoff_cmd = design.add_parser(
        "takeoff", help="component quantities, weight and crew-hours from dimensions"
    )
    _design_arguments(takeoff_cmd)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "design" and subcommand == "takeoff":
        # Pure arithmetic: no database, no actor, disclaimer included.
        return takeoff(_spec(args)).as_dict()
    return NOT_HANDLED
