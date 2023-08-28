"""CLI commands for hire-purchase agreements and reports."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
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
_ID = ("agreement_id", {"type": int})

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "draft a hire-purchase agreement (--line SKU:QTY[:UNIT-PRICE], repeatable)",
        (
            ("--customer-id", {"type": int, "required": True}),
            ("--start", {"required": True, "help": "agreement start, ISO YYYY-MM-DD"}),
            ("--term-months", {"type": int, "required": True}),
            ("--deposit", {"default": "0", "help": "deposit amount, e.g. 250.00"}),
            ("--rate-bp", {"type": int, "default": 0, "help": "annual interest, basis points"}),
            ("--line", {"action": "append", "required": True, "dest": "lines"}),
            ("--notes", {}),
        ),
    ),
    ("list", "list agreements", (("--status", {}), ("--customer-id", {"type": int}))),
    ("show", "show agreement, schedule and payments", (_ID, _AS_OF)),
    (
        "add-line",
        "add a line to a draft agreement",
        (
            _ID,
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
            ("--unit-price", {"help": "default: replacement cost"}),
        ),
    ),
    ("remove-line", "remove a line from a draft agreement", (_ID, ("--sku", {"required": True}))),
    ("activate", "activate (deposit paid, stock committed)", (_ID, _ON)),
    ("cancel", "cancel a draft agreement", (_ID, _ON, ("--reason", {"required": True}))),
    (
        "pay",
        "record a deposit or instalment payment",
        (
            _ID,
            ("--kind", {"choices": ["deposit", "instalment"], "required": True}),
            ("--amount", {"required": True}),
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
            ("--reason", {"required": True}),
            ("--grace-days", {"type": int, "default": 0}),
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
            ("--reason", {"required": True}),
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
        (_AS_OF, ("--within-days", {"type": int, "default": 30})),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "hire-purchase", "hire-purchase (rent-to-own) agreements", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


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
    ("hire-purchase", "create"): lambda db, args, actor: create_agreement(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        start_on=date_or_today(args.start, "start"),
        term_months=args.term_months,
        lines=[_parse_line(line) for line in args.lines],
        deposit_cents=parse_money(args.deposit, field="deposit"),
        interest_rate_bp=args.rate_bp,
        notes=args.notes,
    ),
    ("hire-purchase", "list"): lambda db, args, actor: list_agreements(
        db, status=args.status, customer_id=args.customer_id
    ),
    ("hire-purchase", "show"): lambda db, args, actor: get_agreement(
        db, args.agreement_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("hire-purchase", "add-line"): lambda db, args, actor: add_line(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        sku=args.sku,
        quantity=args.quantity,
        unit_price_cents=(
            parse_money(args.unit_price, field="unit price") if args.unit_price else None
        ),
    ),
    ("hire-purchase", "remove-line"): lambda db, args, actor: remove_line(
        db, actor=actor(args), agreement_id=args.agreement_id, sku=args.sku
    ),
    ("hire-purchase", "activate"): lambda db, args, actor: activate_agreement(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        activated_on=date_or_today(args.on, "on"),
    ),
    ("hire-purchase", "cancel"): lambda db, args, actor: cancel_agreement(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        cancelled_on=date_or_today(args.on, "on"),
        reason=args.reason,
    ),
    ("hire-purchase", "pay"): lambda db, args, actor: record_payment(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        kind=args.kind,
        paid_on=date_or_today(args.on, "on"),
        amount_cents=parse_money(args.amount, field="payment amount"),
        method=args.method,
        reference_text=args.reference,
    ),
    ("hire-purchase", "default"): lambda db, args, actor: mark_defaulted(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        as_of=date_or_today(args.as_of, "as-of"),
        reason=args.reason,
        grace_days=args.grace_days,
    ),
    ("hire-purchase", "reinstate"): lambda db, args, actor: reinstate_agreement(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        as_of=date_or_today(args.as_of, "as-of"),
    ),
    ("hire-purchase", "settlement-quote"): lambda db, args, actor: settlement_quote(
        db, args.agreement_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("hire-purchase", "settle"): lambda db, args, actor: settle_agreement(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        settled_on=date_or_today(args.on, "on"),
    ),
    ("hire-purchase", "repossess"): lambda db, args, actor: repossess_agreement(
        db,
        actor=actor(args),
        agreement_id=args.agreement_id,
        repossessed_on=date_or_today(args.on, "on"),
        reason=args.reason,
        damaged=_parse_damaged(args.damaged),
    ),
    ("report", "hp-arrears"): lambda db, args, actor: arrears_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "hp-portfolio"): lambda db, args, actor: portfolio_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "hp-exposure"): lambda db, args, actor: customer_exposure(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "hp-due"): lambda db, args, actor: due_report(
        db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
    ),
}

dispatch = make_dispatch(_HANDLERS)
