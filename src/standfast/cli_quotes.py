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
from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
)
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


_QUOTE_ID: tuple[str, dict[str, Any]] = id_arg("quote_id")
_DATE_ARG: tuple[str, dict[str, Any]] = ("--date", {"help": "ISO date (default: today)"})
_QUOTE_TERMS: tuple[tuple[str, dict[str, Any]], ...] = (
    int_arg("--customer-id", required=True),
    int_arg("--site-id"),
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
    int_arg("--tax-rate-bp"),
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
            int_arg("--quantity", required=True),
            ("--weekly-rate", {"help": "decimal amount; defaults to catalogue rate"}),
            ("--weeks", {"type": int, "help": "priced weeks (default: hire period or 1)"}),
        ),
    ),
    (
        "remove-line",
        "remove a line from a draft quote",
        (_QUOTE_ID, id_arg("line_id")),
    ),
    ("show", "show a quote with its lines", (_QUOTE_ID,)),
    (
        "list",
        "list quotes",
        (("--status", {"choices": list(QUOTE_STATUSES)}), int_arg("--customer-id")),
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
        (id_arg("design_id"), *_QUOTE_TERMS, *_FROM_DESIGN_TAIL),
    ),
    ("report", "quote funnel: acceptance and conversion rates", ()),
)


def _tax_rate(db: Any, args: Any) -> int:
    return args.tax_rate_bp if args.tax_rate_bp is not None else default_tax_rate_basis_points(db)


def _quote_dates(args: Any) -> dict[str, Any]:
    return {
        "valid_until": parse_date(args.valid_until, field="valid-until date"),
        "hire_start_date": parse_date(args.start, field="hire start date"),
        "hire_end_date": parse_date(args.end, field="hire end date"),
        "deposit_cents": parse_money(args.deposit, field="deposit"),
    }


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
    ("quote", "add-line"): bind(
        add_quote_line,
        optional_money_params=("weekly_rate_cents",),
        rename={"weekly_rate_cents": "weekly_rate"},
    ),
    ("quote", "remove-line"): bind(remove_quote_line),
    ("quote", "show"): bind(get_quote),
    ("quote", "list"): bind(list_quotes),
    ("quote", "send"): bind(send_quote, dates=("sent_on",), rename={"sent_on": "date"}),
    ("quote", "accept"): bind(accept_quote, dates=("accepted_on",), rename={"accepted_on": "date"}),
    ("quote", "reject"): bind(reject_quote, dates=("rejected_on",), rename={"rejected_on": "date"}),
    ("quote", "expire"): bind(expire_quote, dates=("as_of",), rename={"as_of": "date"}),
    ("quote", "convert"): bind(
        convert_quote, dates=("converted_on",), rename={"converted_on": "date"}
    ),
    ("quote", "expire-sweep"): bind(expire_quotes, dates=("as_of",), rename={"as_of": "date"}),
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
    ("quote", "report"): bind(conversion_report),
    ("metrics", None): bind(collect_metrics, dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(("quote", "quotes and conversion to hires", _QUOTE_COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
    standalone=(
        (
            "metrics",
            "operational metrics snapshot (hires, stock, revenue, audit)",
            (("--as-of", {"help": "ISO date (default: today)"}),),
        ),
    ),
)
