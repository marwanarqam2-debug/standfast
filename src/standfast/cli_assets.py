"""CLI commands for the fixed asset register."""

from __future__ import annotations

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
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)

_KINDS = ["vehicle", "equipment", "component_batch", "other"]
_ASSET_ID: tuple[str, dict[str, Any]] = id_arg("asset_id")
_YEAR: tuple[str, dict[str, Any]] = int_arg("--year", required=True)
_AS_OF: tuple[str, dict[str, Any]] = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})

_ASSET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "capitalise an asset",
        (
            ("--kind", {"required": True, "choices": _KINDS}),
            text_arg("--name", required=True),
            ("--acquired", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--cost", {"required": True, "help": "decimal amount"}),
            ("--residual", {"default": "0", "help": "decimal amount"}),
            int_arg("--life-months", required=True),
            (
                "--method",
                {"choices": ["straight_line", "reducing_balance"], "default": "straight_line"},
            ),
            ("--reducing-balance-bp", {"type": int, "help": "annual rate bp"}),
            int_arg("--vehicle-id"),
            ("--component-sku", {}),
            int_arg("--quantity", default=1),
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
            reason_arg(),
        ),
    ),
    (
        "capitalise-receipt",
        "capitalise a received batch at purchase cost",
        (
            id_arg("receipt_id"),
            text_arg("--sku", required=True),
            int_arg("--life-months", required=True),
            ("--residual", {"default": "0"}),
        ),
    ),
    (
        "register-csv",
        "write the register as CSV",
        (text_arg("--path", required=True), _AS_OF, ("--overwrite", {"action": "store_true"})),
    ),
)

_REPORT_COMMANDS: tuple[CommandSpec, ...] = (
    ("depreciation-by-month", "posted depreciation by month", (_YEAR,)),
    (
        "depreciation-forecast",
        "scheduled depreciation ahead",
        (
            ("--from-period", {"required": True, "help": "YYYY-MM"}),
            int_arg("--months", default=12),
        ),
    ),
    ("book-value", "net book value by asset kind", (_AS_OF,)),
    ("disposals", "asset disposals with gain/loss", (_YEAR,)),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("asset", "create"): bind(
        create_asset,
        required_dates=("acquired_on",),
        money=("cost_cents", "residual_cents"),
        rename={
            "acquired_on": "acquired",
            "cost_cents": "cost",
            "residual_cents": "residual",
        },
    ),
    ("asset", "show"): bind(get_asset),
    ("asset", "list"): bind(list_assets),
    ("asset", "depreciate"): bind(run_depreciation),
    ("asset", "depreciate-range"): bind(run_depreciation_range),
    ("asset", "dispose"): bind(
        dispose_asset,
        required_dates=("disposed_on",),
        money=("proceeds_cents",),
        rename={"proceeds_cents": "proceeds"},
    ),
    ("asset", "capitalise-receipt"): bind(
        capitalise_from_receipt,
        money=("residual_cents",),
        rename={"residual_cents": "residual"},
    ),
    ("asset", "register-csv"): bind(export_register_csv, today_dates=("as_of",)),
    ("report", "depreciation-by-month"): bind(depreciation_by_month),
    ("report", "depreciation-forecast"): bind(depreciation_forecast),
    ("report", "disposals"): bind(disposal_report),
    ("report", "book-value"): bind(book_value_report, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(("asset", "fixed asset register", _ASSET_COMMANDS),),
    reports=_REPORT_COMMANDS,
    handlers=_HANDLERS,
)
