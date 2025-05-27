"""CLI commands for hire-purchase agreements and reports."""

from __future__ import annotations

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
from standfast.errors import ValidationError
from standfast.hire_purchase import (
    LineSpec,
    add_line,
    create_agreement,
    get_agreement,
    list_agreements,
    remove_line,
)
from standfast.hire_purchase_lifecycle import (
    activate_agreement,
    cancel_agreement,
    mark_defaulted,
    record_payment,
    reinstate_agreement,
    repossess_agreement,
    settle_agreement,
    settlement_quote,
)
from standfast.hire_purchase_reports import (
    arrears_report,
    customer_exposure,
    due_report,
    portfolio_report,
)
from standfast.money import parse_money

_AS_OF = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})
_ON = ("--on", {"help": "ISO YYYY-MM-DD (default: today)"})
_ID = id_arg("agreement_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "draft a hire-purchase agreement (--line SKU:QTY[:UNIT-PRICE], repeatable)",
        (
            int_arg("--customer-id", required=True),
            ("--start", {"required": True, "help": "agreement start, ISO YYYY-MM-DD"}),
            int_arg("--term-months", required=True),
            ("--deposit", {"default": "0", "help": "deposit amount, e.g. 250.00"}),
            ("--rate-bp", {"type": int, "default": 0, "help": "annual interest, basis points"}),
            ("--line", {"action": "append", "required": True, "dest": "lines"}),
            ("--notes", {}),
        ),
    ),
    ("list", "list agreements", (("--status", {}), int_arg("--customer-id"))),
    ("show", "show agreement, schedule and payments", (_ID, _AS_OF)),
    (
        "add-line",
        "add a line to a draft agreement",
        (
            _ID,
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            ("--unit-price", {"help": "default: replacement cost"}),
        ),
    ),
    (
        "remove-line",
        "remove a line from a draft agreement",
        (_ID, text_arg("--sku", required=True)),
    ),
    ("activate", "activate (deposit paid, stock committed)", (_ID, _ON)),
    ("cancel", "cancel a draft agreement", (_ID, _ON, reason_arg())),
    (
        "pay",
        "record a deposit or instalment payment",
        (
            _ID,
            ("--kind", {"choices": ["deposit", "instalment"], "required": True}),
            text_arg("--amount", required=True),
            _ON,
            (
                "--method",
                {"choices": ["cash", "bank", "card", "cheque", "other"], "default": "bank"},
            ),
            ("--reference", {}),
        ),
    ),
    (
        "default",
        "mark an agreement in arrears as defaulted",
        (
            _ID,
            _AS_OF,
            reason_arg(),
            int_arg("--grace-days", default=0),
        ),
    ),
    ("reinstate", "reinstate a defaulted agreement once arrears clear", (_ID, _AS_OF)),
    ("settlement-quote", "early-settlement figure with rebate", (_ID, _AS_OF)),
    ("settle", "settle early and transfer ownership", (_ID, _ON)),
    (
        "repossess",
        "repossess a defaulted agreement's units (--damaged SKU:QTY, repeatable)",
        (
            _ID,
            _ON,
            reason_arg(),
            ("--damaged", {"action": "append", "default": []}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("hp-arrears", "hire-purchase agreements in arrears, oldest first", (_AS_OF,)),
    ("hp-portfolio", "hire-purchase book totals", (_AS_OF,)),
    ("hp-exposure", "per-customer hire-purchase exposure", (_AS_OF,)),
    (
        "hp-due",
        "instalments due within a window",
        (_AS_OF, int_arg("--within-days", default=30)),
    ),
)


def _parse_line(text: str) -> LineSpec:
    parts = text.split(":")
    if len(parts) not in (2, 3) or not parts[0].strip():
        raise ValidationError(
            f"line must be SKU:QTY[:UNIT-PRICE]: {text!r}", code="hp_line_invalid"
        )
    try:
        quantity = int(parts[1])
    except ValueError:
        raise ValidationError(
            f"line quantity must be a whole number: {text!r}", code="hp_line_invalid"
        ) from None
    price = parse_money(parts[2], field="unit price") if len(parts) == 3 else None
    return (parts[0].strip(), quantity, price)


def _parse_damaged(entries: list[str]) -> dict[str, int]:
    damaged: dict[str, int] = {}
    for entry in entries:
        sku, separator, quantity = entry.partition(":")
        if not separator or not sku.strip():
            raise ValidationError(f"damaged must be SKU:QTY: {entry!r}", code="hp_damaged_invalid")
        try:
            damaged[sku.strip()] = int(quantity)
        except ValueError:
            raise ValidationError(
                f"damaged quantity must be a whole number: {entry!r}",
                code="hp_damaged_invalid",
            ) from None
    return damaged


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("hire-purchase", "create"): bind(
        create_agreement,
        today_dates=("start_on",),
        money=("deposit_cents",),
        rename={"start_on": "start", "deposit_cents": "deposit", "interest_rate_bp": "rate_bp"},
        transforms={"lines": lambda values: [_parse_line(v) for v in values]},
    ),
    ("hire-purchase", "list"): bind(list_agreements),
    ("hire-purchase", "show"): bind(get_agreement, today_dates=("as_of",)),
    ("hire-purchase", "add-line"): bind(
        add_line,
        optional_money_params=("unit_price_cents",),
        rename={"unit_price_cents": "unit_price"},
    ),
    ("hire-purchase", "remove-line"): bind(remove_line),
    ("hire-purchase", "activate"): bind(
        activate_agreement, today_dates=("activated_on",), rename={"activated_on": "on"}
    ),
    ("hire-purchase", "cancel"): bind(
        cancel_agreement, today_dates=("cancelled_on",), rename={"cancelled_on": "on"}
    ),
    ("hire-purchase", "pay"): bind(
        record_payment,
        today_dates=("paid_on",),
        money=("amount_cents",),
        rename={"paid_on": "on", "amount_cents": "amount", "reference_text": "reference"},
    ),
    ("hire-purchase", "default"): bind(mark_defaulted, today_dates=("as_of",)),
    ("hire-purchase", "reinstate"): bind(reinstate_agreement, today_dates=("as_of",)),
    ("hire-purchase", "settlement-quote"): bind(settlement_quote, today_dates=("as_of",)),
    ("hire-purchase", "settle"): bind(
        settle_agreement, today_dates=("settled_on",), rename={"settled_on": "on"}
    ),
    ("hire-purchase", "repossess"): bind(
        repossess_agreement,
        today_dates=("repossessed_on",),
        rename={"repossessed_on": "on"},
        transforms={"damaged": _parse_damaged},
    ),
    ("report", "hp-arrears"): bind(arrears_report, today_dates=("as_of",)),
    ("report", "hp-portfolio"): bind(portfolio_report, today_dates=("as_of",)),
    ("report", "hp-exposure"): bind(customer_exposure, today_dates=("as_of",)),
    ("report", "hp-due"): bind(due_report, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(("hire-purchase", "hire-purchase (rent-to-own) agreements", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
