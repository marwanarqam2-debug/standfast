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
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.cli_args import CommandSpec, Handler, add_group, make_dispatch, optional_date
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
from standfast.validate import parse_date

_DESIGN_ARGS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("--facade-length", {"required": True, "help": "facade length in metres"}),
    ("--height", {"required": True, "help": "scaffold height in metres"}),
    ("--bay-length", {"default": "2.0", "help": "nominal bay length in metres"}),
    ("--lift-height", {"default": "2.0", "help": "lift height in metres"}),
    ("--width", {"default": "1.2", "help": "scaffold width in metres"}),
    ("--boarded-lifts", {"type": int, "help": "boarded lifts (default: every lift)"}),
    (
        "--load-class",
        {
            "default": "medium",
            "choices": list(LOAD_CLASSES),
            "help": "light 75, medium 200, heavy 300 kg/m2",
        },
    ),
    (
        "--tie-pattern",
        {"default": "alternate_bay_alternate_lift", "choices": list(TIE_PATTERNS)},
    ),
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


_QUOTE_ID: tuple[str, dict[str, Any]] = ("quote_id", {"type": int})
_DATE_ARG: tuple[str, dict[str, Any]] = ("--date", {"help": "ISO date (default: today)"})
_QUOTE_TERMS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("--customer-id", {"type": int, "required": True}),
    ("--site-id", {"type": int}),
    ("--valid-until", {"required": True, "help": "ISO date YYYY-MM-DD"}),
    ("--start", {"required": True, "help": "hire start, ISO date"}),
    ("--end", {"required": True, "help": "hire end, ISO date"}),
)
_SKU_MAP: tuple[str, dict[str, Any]] = (
    "--sku-map",
    {
        "action": "append",
        "default": [],
        "metavar": "ITEM=SKU",
        "help": "override a take-off item's catalogue SKU (repeatable)",
    },
)
_FROM_DESIGN_TAIL: tuple[tuple[str, dict[str, Any]], ...] = (
    ("--deposit", {"default": "0"}),
    ("--tax-rate-bp", {"type": int}),
    ("--notes", {}),
    _SKU_MAP,
)

_QUOTE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft quote",
        (
            *_QUOTE_TERMS,
            ("--deposit", {"default": "0", "help": "decimal amount held as security"}),
            (
                "--tax-rate-bp",
                {"type": int, "help": "tax rate bp, 2000 = 20%% (default: settings)"},
            ),
            ("--contract-id", {"type": int, "help": "framework contract id"}),
            ("--notes", {}),
        ),
    ),
    (
        "add-line",
        "add a component or manual line to a draft",
        (
            _QUOTE_ID,
            ("--kind", {"default": "component", "choices": list(LINE_KINDS)}),
            ("--sku", {"help": "catalogue SKU (component lines)"}),
            ("--description", {"help": "line description (manual lines)"}),
            ("--quantity", {"type": int, "required": True}),
            ("--weekly-rate", {"help": "decimal amount; defaults to catalogue rate"}),
            ("--weeks", {"type": int, "help": "priced weeks (default: hire period or 1)"}),
        ),
    ),
    (
        "remove-line",
        "remove a line from a draft quote",
        (_QUOTE_ID, ("line_id", {"type": int})),
    ),
    ("show", "show a quote with its lines", (_QUOTE_ID,)),
    (
        "list",
        "list quotes",
        (("--status", {"choices": list(QUOTE_STATUSES)}), ("--customer-id", {"type": int})),
    ),
    ("send", "send a draft quote, locking its lines", (_QUOTE_ID, _DATE_ARG)),
    ("accept", "accept a sent quote within its validity", (_QUOTE_ID, _DATE_ARG)),
    ("reject", "reject a draft or sent quote", (_QUOTE_ID, _DATE_ARG)),
    ("expire", "expire a quote whose validity has run out", (_QUOTE_ID, _DATE_ARG)),
    ("convert", "convert an accepted quote to a draft hire", (_QUOTE_ID, _DATE_ARG)),
    (
        "expire-sweep",
        "expire every lapsed open quote",
        (("--date", {"help": "as-of ISO date (default: today)"}),),
    ),
    (
        "from-design",
        "draft a quote from a design take-off",
        (*_QUOTE_TERMS, *_FROM_DESIGN_TAIL, *_DESIGN_ARGS),
    ),
    (
        "from-saved-design",
        "draft a quote from a saved design of any kind",
        (("design_id", {"type": int}), *_QUOTE_TERMS, *_FROM_DESIGN_TAIL),
    ),
    ("report", "quote funnel: acceptance and conversion rates", ()),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "quote", "quotes and conversion to hires", _QUOTE_COMMANDS)
    metrics = sub.add_parser(
        "metrics", help="operational metrics snapshot (hires, stock, revenue, audit)"
    )
    metrics.add_argument("--as-of", help="ISO date (default: today)")


def _tax_rate(db: Any, args: Any) -> int:
    return args.tax_rate_bp if args.tax_rate_bp is not None else default_tax_rate_basis_points(db)


def _quote_dates(args: Any) -> dict[str, Any]:
    return {
        "valid_until": parse_date(args.valid_until, field="valid-until date"),
        "hire_start_date": parse_date(args.start, field="hire start date"),
        "hire_end_date": parse_date(args.end, field="hire end date"),
        "deposit_cents": parse_money(args.deposit, field="deposit"),
    }


def _lifecycle(fn: Any, field: str) -> Handler:
    def run(db: Any, args: Any, actor: Any) -> Any:
        return fn(
            db,
            actor=actor(args),
            quote_id=args.quote_id,
            **{field: optional_date(args.date, "date")},
        )

    return run


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("quote", "create"): lambda db, args, actor: create_quote(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        site_id=args.site_id,
        **_quote_dates(args),
        tax_rate_basis_points=_tax_rate(db, args),
        notes=args.notes,
        contract_id=args.contract_id,
    ),
    ("quote", "add-line"): lambda db, args, actor: add_quote_line(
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
    ),
    ("quote", "remove-line"): lambda db, args, actor: remove_quote_line(
        db, actor=actor(args), quote_id=args.quote_id, line_id=args.line_id
    ),
    ("quote", "show"): lambda db, args, actor: get_quote(db, args.quote_id),
    ("quote", "list"): lambda db, args, actor: list_quotes(
        db, status=args.status, customer_id=args.customer_id
    ),
    ("quote", "send"): _lifecycle(send_quote, "sent_on"),
    ("quote", "accept"): _lifecycle(accept_quote, "accepted_on"),
    ("quote", "reject"): _lifecycle(reject_quote, "rejected_on"),
    ("quote", "expire"): _lifecycle(expire_quote, "as_of"),
    ("quote", "convert"): _lifecycle(convert_quote, "converted_on"),
    ("quote", "expire-sweep"): lambda db, args, actor: expire_quotes(
        db, actor=actor(args), as_of=optional_date(args.date, "date")
    ),
    ("quote", "from-design"): lambda db, args, actor: create_quote_from_design(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        site_id=args.site_id,
        spec=_spec(args),
        **_quote_dates(args),
        tax_rate_basis_points=_tax_rate(db, args),
        notes=args.notes,
        sku_mapping=_sku_mapping(args.sku_map),
    ),
    ("quote", "from-saved-design"): lambda db, args, actor: create_quote_from_saved_design(
        db,
        actor=actor(args),
        design_id=args.design_id,
        customer_id=args.customer_id,
        site_id=args.site_id,
        **_quote_dates(args),
        tax_rate_basis_points=_tax_rate(db, args),
        notes=args.notes,
        sku_mapping=_sku_mapping(args.sku_map),
    ),
    ("quote", "report"): lambda db, args, actor: conversion_report(db),
    ("metrics", None): lambda db, args, actor: collect_metrics(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
}

dispatch = make_dispatch(_HANDLERS)
