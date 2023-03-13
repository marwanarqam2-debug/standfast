"""CLI commands for quotes and metrics.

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

from standfast.analytics.metrics import collect_metrics
from standfast.cli_args import NOT_HANDLED, optional_date
from standfast.design import LOAD_CLASSES, TIE_PATTERNS, ScaffoldSpec, make_spec
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.quote_conversion import conversion_report, convert_quote
from standfast.quote_design import create_quote_from_design, create_quote_from_saved_design
from standfast.quote_lifecycle import (
    accept_quote,
    expire_quote,
    expire_quotes,
    reject_quote,
    send_quote,
)
from standfast.quotes import (
    LINE_KINDS,
    QUOTE_STATUSES,
    add_quote_line,
    create_quote,
    get_quote,
    list_quotes,
    remove_quote_line,
)
from standfast.settings import default_tax_rate_basis_points
from standfast.store import Database
from standfast.validate import parse_date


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


def _sku_mapping(entries: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in entries:
        key, separator, sku = entry.partition("=")
        if not separator or not key.strip() or not sku.strip():
            raise ValidationError(
                f"--sku-map expects ITEM=SKU: {entry!r}",
                code="quote_design_mapping_invalid",
            )
        mapping[key.strip()] = sku.strip()
    return mapping


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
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
        help="tax rate bp, 2000 = 20%% (default: settings)",
    )
    create.add_argument("--contract-id", type=int, help="framework contract id")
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

    for name, help_text in (
        ("send", "send a draft quote, locking its lines"),
        ("accept", "accept a sent quote within its validity"),
        ("reject", "reject a draft or sent quote"),
        ("expire", "expire a quote whose validity has run out"),
        ("convert", "convert an accepted quote to a draft hire"),
    ):
        cmd = quote.add_parser(name, help=help_text)
        cmd.add_argument("quote_id", type=int)
        cmd.add_argument("--date", help="ISO date (default: today)")
    sweep = quote.add_parser("expire-sweep", help="expire every lapsed open quote")
    sweep.add_argument("--date", help="as-of ISO date (default: today)")

    from_design = quote.add_parser("from-design", help="draft a quote from a design take-off")
    from_design.add_argument("--customer-id", type=int, required=True)
    from_design.add_argument("--site-id", type=int)
    from_design.add_argument("--valid-until", required=True, help="ISO date YYYY-MM-DD")
    from_design.add_argument("--start", required=True, help="hire start, ISO date")
    from_design.add_argument("--end", required=True, help="hire end, ISO date")
    from_design.add_argument("--deposit", default="0")
    from_design.add_argument("--tax-rate-bp", type=int)
    from_design.add_argument("--notes")
    from_design.add_argument(
        "--sku-map",
        action="append",
        default=[],
        metavar="ITEM=SKU",
        help="override a take-off item's catalogue SKU (repeatable)",
    )
    _design_arguments(from_design)
    from_saved = quote.add_parser(
        "from-saved-design", help="draft a quote from a saved design of any kind"
    )
    from_saved.add_argument("design_id", type=int)
    from_saved.add_argument("--customer-id", type=int, required=True)
    from_saved.add_argument("--site-id", type=int)
    from_saved.add_argument("--valid-until", required=True, help="ISO date YYYY-MM-DD")
    from_saved.add_argument("--start", required=True, help="hire start, ISO date")
    from_saved.add_argument("--end", required=True, help="hire end, ISO date")
    from_saved.add_argument("--deposit", default="0")
    from_saved.add_argument("--tax-rate-bp", type=int)
    from_saved.add_argument("--notes")
    from_saved.add_argument(
        "--sku-map",
        action="append",
        default=[],
        metavar="ITEM=SKU",
        help="override a take-off item's catalogue SKU (repeatable)",
    )
    quote.add_parser("report", help="quote funnel: acceptance and conversion rates")

    metrics = sub.add_parser(
        "metrics", help="operational metrics snapshot (hires, stock, revenue, audit)"
    )
    metrics.add_argument("--as-of", help="ISO date (default: today)")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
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
                tax_rate_basis_points=(
                    args.tax_rate_bp
                    if args.tax_rate_bp is not None
                    else default_tax_rate_basis_points(db)
                ),
                notes=args.notes,
                contract_id=args.contract_id,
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

        if subcommand in ("send", "accept", "reject", "expire", "convert"):
            on = optional_date(args.date, "date")
            if subcommand == "send":
                return send_quote(db, actor=actor(args), quote_id=args.quote_id, sent_on=on)
            if subcommand == "accept":
                return accept_quote(db, actor=actor(args), quote_id=args.quote_id, accepted_on=on)
            if subcommand == "reject":
                return reject_quote(db, actor=actor(args), quote_id=args.quote_id, rejected_on=on)
            if subcommand == "expire":
                return expire_quote(db, actor=actor(args), quote_id=args.quote_id, as_of=on)
            return convert_quote(db, actor=actor(args), quote_id=args.quote_id, converted_on=on)
        if subcommand == "expire-sweep":
            on = optional_date(args.date, "date")
            return expire_quotes(db, actor=actor(args), as_of=on)

        if subcommand == "from-design":
            mapping = _sku_mapping(args.sku_map)
            return create_quote_from_design(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                site_id=args.site_id,
                spec=_spec(args),
                valid_until=parse_date(args.valid_until, field="valid-until date"),
                hire_start_date=parse_date(args.start, field="hire start date"),
                hire_end_date=parse_date(args.end, field="hire end date"),
                deposit_cents=parse_money(args.deposit, field="deposit"),
                tax_rate_basis_points=(
                    args.tax_rate_bp
                    if args.tax_rate_bp is not None
                    else default_tax_rate_basis_points(db)
                ),
                notes=args.notes,
                sku_mapping=mapping,
            )
        if subcommand == "from-saved-design":
            return create_quote_from_saved_design(
                db,
                actor=actor(args),
                design_id=args.design_id,
                customer_id=args.customer_id,
                site_id=args.site_id,
                valid_until=parse_date(args.valid_until, field="valid-until date"),
                hire_start_date=parse_date(args.start, field="hire start date"),
                hire_end_date=parse_date(args.end, field="hire end date"),
                deposit_cents=parse_money(args.deposit, field="deposit"),
                tax_rate_basis_points=(
                    args.tax_rate_bp
                    if args.tax_rate_bp is not None
                    else default_tax_rate_basis_points(db)
                ),
                notes=args.notes,
                sku_mapping=_sku_mapping(args.sku_map),
            )
        if subcommand == "report":
            return conversion_report(db)

    if command == "metrics":
        as_of = optional_date(args.as_of, "as-of date")
        return collect_metrics(db, as_of=as_of)
    return NOT_HANDLED
