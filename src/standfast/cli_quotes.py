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
from standfast.money import parse_money
from standfast.quotes import (
    LINE_KINDS,
    QUOTE_STATUSES,
    add_quote_line,
    create_quote,
    get_quote,
    list_quotes,
    remove_quote_line,
)
from standfast.store import Database
from standfast.validate import parse_date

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

    quote = sub.add_parser("quote", help="quotes and conversion to hires").add_subparsers(
        dest="subcommand", required=True
    )
    create = quote.add_parser("create", help="create a draft quote")
    create.add_argument("--customer-id", type=int, required=True)
    create.add_argument("--site-id", type=int)
    create.add_argument("--valid-until", required=True, help="ISO date YYYY-MM-DD")
    create.add_argument("--start", required=True, help="hire start, ISO date")
    create.add_argument("--end", required=True, help="hire end, ISO date")
    create.add_argument("--deposit", default="0", help="decimal amount held as security")
    create.add_argument(
        "--tax-rate-bp",
        type=int,
        default=0,
        help="tax rate in basis points (2000 = 20%%), on the subtotal",
    )
    create.add_argument("--notes")
    line = quote.add_parser("add-line", help="add a component or manual line to a draft")
    line.add_argument("quote_id", type=int)
    line.add_argument("--kind", default="component", choices=list(LINE_KINDS))
    line.add_argument("--sku", help="catalogue SKU (component lines)")
    line.add_argument("--description", help="line description (manual lines)")
    line.add_argument("--quantity", type=int, required=True)
    line.add_argument("--weekly-rate", help="decimal amount; defaults to catalogue rate")
    line.add_argument("--weeks", type=int, help="priced weeks (default: hire period or 1)")
    remove = quote.add_parser("remove-line", help="remove a line from a draft quote")
    remove.add_argument("quote_id", type=int)
    remove.add_argument("line_id", type=int)
    show = quote.add_parser("show", help="show a quote with its lines")
    show.add_argument("quote_id", type=int)
    listing = quote.add_parser("list", help="list quotes")
    listing.add_argument("--status", choices=list(QUOTE_STATUSES))
    listing.add_argument("--customer-id", type=int)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "design" and subcommand == "takeoff":
        # Pure arithmetic: no database, no actor, disclaimer included.
        return takeoff(_spec(args)).as_dict()

    if command == "quote":
        if subcommand == "create":
            return create_quote(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                site_id=args.site_id,
                valid_until=parse_date(args.valid_until, field="valid-until date"),
                hire_start_date=parse_date(args.start, field="hire start date"),
                hire_end_date=parse_date(args.end, field="hire end date"),
                deposit_cents=parse_money(args.deposit, field="deposit"),
                tax_rate_basis_points=args.tax_rate_bp,
                notes=args.notes,
            )
        if subcommand == "add-line":
            return add_quote_line(
                db,
                actor=actor(args),
                quote_id=args.quote_id,
                kind=args.kind,
                sku=args.sku,
                description=args.description,
                quantity=args.quantity,
                weekly_rate_cents=(
                    parse_money(args.weekly_rate, field="weekly rate")
                    if args.weekly_rate is not None
                    else None
                ),
                weeks=args.weeks,
            )
        if subcommand == "remove-line":
            return remove_quote_line(
                db, actor=actor(args), quote_id=args.quote_id, line_id=args.line_id
            )
        if subcommand == "show":
            return get_quote(db, args.quote_id)
        if subcommand == "list":
            return list_quotes(db, status=args.status, customer_id=args.customer_id)
    return NOT_HANDLED
