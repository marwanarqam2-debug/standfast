"""CLI commands for the fixed asset register."""

from __future__ import annotations

import argparse
from typing import Any

from standfast.asset_reports import (
    book_value_report,
    depreciation_by_month,
    depreciation_forecast,
    disposal_report,
    export_register_csv,
)
from standfast.assets import (
    capitalise_from_receipt,
    create_asset,
    dispose_asset,
    get_asset,
    list_assets,
    run_depreciation,
    run_depreciation_range,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
from standfast.money import parse_money
from standfast.validate import parse_date

_KINDS = ["vehicle", "equipment", "component_batch", "other"]
_ASSET_ID: tuple[str, dict[str, Any]] = ("asset_id", {"type": int})
_YEAR: tuple[str, dict[str, Any]] = ("--year", {"type": int, "required": True})
_AS_OF: tuple[str, dict[str, Any]] = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})

_ASSET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "capitalise an asset",
        (
            ("--kind", {"required": True, "choices": _KINDS}),
            ("--name", {"required": True}),
            ("--acquired", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--cost", {"required": True, "help": "decimal amount"}),
            ("--residual", {"default": "0", "help": "decimal amount"}),
            ("--life-months", {"type": int, "required": True}),
            (
                "--method",
                {"choices": ["straight_line", "reducing_balance"], "default": "straight_line"},
            ),
            ("--reducing-balance-bp", {"type": int, "help": "annual rate bp"}),
            ("--vehicle-id", {"type": int}),
            ("--component-sku", {}),
            ("--quantity", {"type": int, "default": 1}),
            ("--notes", {}),
        ),
    ),
    ("show", "show an asset with schedule and entries", (_ASSET_ID,)),
    (
        "list",
        "list assets",
        (("--status", {"choices": ["in_service", "disposed"]}), ("--kind", {"choices": _KINDS})),
    ),
    (
        "depreciate",
        "post one month of depreciation (idempotent)",
        (("--period", {"required": True, "help": "YYYY-MM"}),),
    ),
    (
        "depreciate-range",
        "catch up depreciation across a period range",
        (
            ("--from", {"dest": "from_period", "required": True}),
            ("--to", {"dest": "to_period", "required": True}),
        ),
    ),
    (
        "dispose",
        "dispose of an asset",
        (
            _ASSET_ID,
            ("--disposed-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--proceeds", {"required": True, "help": "decimal amount"}),
            ("--reason", {"required": True}),
        ),
    ),
    (
        "capitalise-receipt",
        "capitalise a received batch at purchase cost",
        (
            ("receipt_id", {"type": int}),
            ("--sku", {"required": True}),
            ("--life-months", {"type": int, "required": True}),
            ("--residual", {"default": "0"}),
        ),
    ),
    (
        "register-csv",
        "write the register as CSV",
        (("--path", {"required": True}), _AS_OF, ("--overwrite", {"action": "store_true"})),
    ),
)

_REPORT_COMMANDS: tuple[CommandSpec, ...] = (
    ("depreciation-by-month", "posted depreciation by month", (_YEAR,)),
    (
        "depreciation-forecast",
        "scheduled depreciation ahead",
        (
            ("--from-period", {"required": True, "help": "YYYY-MM"}),
            ("--months", {"type": int, "default": 12}),
        ),
    ),
    ("book-value", "net book value by asset kind", (_AS_OF,)),
    ("disposals", "asset disposals with gain/loss", (_YEAR,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "asset", "fixed asset register", _ASSET_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORT_COMMANDS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("asset", "create"): lambda db, args, actor: create_asset(
        db,
        actor=actor(args),
        kind=args.kind,
        name=args.name,
        acquired_on=parse_date(args.acquired, field="acquired date"),
        cost_cents=parse_money(args.cost, field="cost"),
        residual_cents=parse_money(args.residual, field="residual"),
        life_months=args.life_months,
        method=args.method,
        reducing_balance_bp=args.reducing_balance_bp,
        vehicle_id=args.vehicle_id,
        component_sku=args.component_sku,
        quantity=args.quantity,
        notes=args.notes,
    ),
    ("asset", "show"): lambda db, args, actor: get_asset(db, args.asset_id),
    ("asset", "list"): lambda db, args, actor: list_assets(db, status=args.status, kind=args.kind),
    ("asset", "depreciate"): lambda db, args, actor: run_depreciation(
        db, actor=actor(args), period=args.period
    ),
    ("asset", "depreciate-range"): lambda db, args, actor: run_depreciation_range(
        db, actor=actor(args), from_period=args.from_period, to_period=args.to_period
    ),
    ("asset", "dispose"): lambda db, args, actor: dispose_asset(
        db,
        actor=actor(args),
        asset_id=args.asset_id,
        disposed_on=parse_date(args.disposed_on, field="disposal date"),
        proceeds_cents=parse_money(args.proceeds, field="proceeds"),
        reason=args.reason,
    ),
    ("asset", "capitalise-receipt"): lambda db, args, actor: capitalise_from_receipt(
        db,
        actor=actor(args),
        receipt_id=args.receipt_id,
        sku=args.sku,
        life_months=args.life_months,
        residual_cents=parse_money(args.residual, field="residual"),
    ),
    ("asset", "register-csv"): lambda db, args, actor: export_register_csv(
        db,
        actor=actor(args),
        path=args.path,
        as_of=date_or_today(args.as_of, "as-of"),
        overwrite=args.overwrite,
    ),
    ("report", "depreciation-by-month"): lambda db, args, actor: depreciation_by_month(
        db, year=args.year
    ),
    ("report", "depreciation-forecast"): lambda db, args, actor: depreciation_forecast(
        db, from_period=args.from_period, months=args.months
    ),
    ("report", "disposals"): lambda db, args, actor: disposal_report(db, year=args.year),
    ("report", "book-value"): lambda db, args, actor: book_value_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
