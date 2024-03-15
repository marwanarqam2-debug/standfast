"""CLI commands for framework contracts and call-off orders."""

from __future__ import annotations

import argparse
from typing import Any

from standfast.call_offs import (
    add_call_off_line,
    cancel_call_off,
    create_call_off,
    fulfil_call_off,
    get_call_off,
    list_call_offs,
    place_call_off,
    remove_call_off_line,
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
    reason_arg,
    text_arg,
)
from standfast.contract_reports import (
    accrue_rebate,
    commitment_report,
    contract_spend,
    credit_accrual,
    expiry_report,
    list_accruals,
    rebate_liability_report,
    rebate_preview,
    shortfall_invoice,
    spend_by_month,
)
from standfast.contracts import (
    activate_contract,
    create_contract,
    get_contract,
    list_contracts,
    remove_rebate_tier,
    renew_contract,
    set_rebate_tier,
    terminate_contract,
)
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.validate import parse_date


def _parse_line(value: str) -> tuple[str, int]:
    parts = value.split(":")
    if len(parts) != 2 or not parts[0].strip():
        raise ValidationError(
            f"call-off line must be 'SKU:QUANTITY': {value!r}", code="call_off_line_format"
        )
    try:
        quantity = int(parts[1])
    except ValueError:
        raise ValidationError(
            f"call-off line quantity must be an integer: {value!r}",
            code="call_off_line_format",
        ) from None
    return parts[0].strip(), quantity


_CONTRACT_ID = id_arg("contract_id")
_ORDER_ID = id_arg("order_id")
_AS_OF = ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})
_PERIOD = (
    _CONTRACT_ID,
    ("--from", {"dest": "period_from", "required": True, "help": "ISO YYYY-MM-DD"}),
    ("--to", {"dest": "period_to", "required": True, "help": "ISO YYYY-MM-DD"}),
)
_TERM = (
    ("--starts", {"required": True, "help": "ISO YYYY-MM-DD"}),
    ("--ends", {"required": True, "help": "ISO YYYY-MM-DD"}),
)

_CONTRACT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft framework contract",
        (
            int_arg("--customer-id", required=True),
            text_arg("--title", required=True),
            *_TERM,
            ("--min-spend", {"default": "0", "help": "committed minimum spend, decimal"}),
            int_arg("--min-units", default=0),
            ("--price-list-id", {"type": int, "help": "rate card price list id"}),
            ("--notes", {}),
        ),
    ),
    ("show", "show one contract with rebate tiers", (_CONTRACT_ID, _AS_OF)),
    ("activate", "activate a draft contract", (_CONTRACT_ID,)),
    ("accruals", "list rebate accruals", (_CONTRACT_ID,)),
    (
        "list",
        "list contracts",
        (
            int_arg("--customer-id"),
            ("--status", {"choices": ["draft", "active", "terminated", "expired"]}),
            _AS_OF,
        ),
    ),
    ("terminate", "terminate a contract", (_CONTRACT_ID, reason_arg())),
    (
        "rebate-tier",
        "set a rebate tier (draft only)",
        (
            _CONTRACT_ID,
            ("--threshold", {"required": True, "help": "spend threshold, decimal"}),
            ("--rebate-bp", {"type": int, "required": True, "help": "rebate bp, 500 = 5%%"}),
        ),
    ),
    (
        "rebate-tier-remove",
        "remove a rebate tier",
        (
            _CONTRACT_ID,
            ("--threshold", {"required": True, "help": "spend threshold, decimal"}),
        ),
    ),
    ("spend", "net spend and units in a period", _PERIOD),
    ("spend-by-month", "net spend per month of term", (_CONTRACT_ID,)),
    ("commitment", "commitment pace report", (_CONTRACT_ID, _AS_OF)),
    ("rebate-preview", "preview a period rebate", _PERIOD),
    ("rebate-accrue", "accrue a period rebate", _PERIOD),
    (
        "shortfall-invoice",
        "draft invoice for unmet minimum spend (after term)",
        (_CONTRACT_ID, _AS_OF),
    ),
    (
        "renew",
        "clone into a new draft term, tiers included",
        (_CONTRACT_ID, *_TERM, ("--title", {})),
    ),
    (
        "rebate-credit",
        "credit an accrual against an invoice",
        (
            id_arg("accrual_id"),
            int_arg("--invoice-id", required=True),
            ("--issued-on", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
)

_CALL_OFF_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft call-off",
        (
            int_arg("--contract-id", required=True),
            ("--required-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--required-to", {"required": True, "help": "ISO YYYY-MM-DD"}),
            (
                "--line",
                {
                    "action": "append",
                    "required": True,
                    "metavar": "SKU:QUANTITY",
                    "help": "repeatable",
                },
            ),
            int_arg("--site-id"),
            ("--notes", {}),
        ),
    ),
    ("show", "show one call-off", (_ORDER_ID,)),
    ("place", "place a draft call-off", (_ORDER_ID,)),
    ("fulfil", "fulfil into a draft hire", (_ORDER_ID,)),
    (
        "add-line",
        "add/increase a draft call-off line",
        (_ORDER_ID, text_arg("--sku", required=True), int_arg("--quantity", required=True)),
    ),
    ("remove-line", "remove a draft call-off line", (_ORDER_ID, text_arg("--sku", required=True))),
    ("cancel", "cancel a call-off", (_ORDER_ID, reason_arg())),
    (
        "list",
        "list call-offs",
        (
            int_arg("--contract-id"),
            ("--status", {"choices": ["draft", "placed", "fulfilled", "cancelled"]}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "contract-expiry",
        "contracts expiring soon or expired",
        (_AS_OF, int_arg("--within-days", default=90)),
    ),
    ("rebate-liability", "accrued uncredited rebates owed", ()),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "contract", "framework contracts", _CONTRACT_COMMANDS)
    add_group(sub, "call-off", "call-off orders", _CALL_OFF_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _period(args: Any) -> dict[str, Any]:
    return {
        "contract_id": args.contract_id,
        "period_start": parse_date(args.period_from, field="period start"),
        "period_end": parse_date(args.period_to, field="period end"),
    }


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("contract", "create"): lambda db, args, actor: create_contract(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        title=args.title,
        starts_on=parse_date(args.starts, field="start date"),
        ends_on=parse_date(args.ends, field="end date"),
        committed_min_spend_cents=parse_money(args.min_spend, field="minimum spend"),
        committed_min_units=args.min_units,
        price_list_id=args.price_list_id,
        notes=args.notes,
    ),
    ("contract", "show"): bind(get_contract, dates=("as_of",)),
    ("contract", "list"): bind(list_contracts, dates=("as_of",)),
    ("contract", "activate"): bind(activate_contract),
    ("contract", "terminate"): bind(terminate_contract),
    ("contract", "rebate-tier"): lambda db, args, actor: set_rebate_tier(
        db,
        actor=actor(args),
        contract_id=args.contract_id,
        threshold_cents=parse_money(args.threshold, field="threshold"),
        rebate_basis_points=args.rebate_bp,
    ),
    ("contract", "rebate-tier-remove"): lambda db, args, actor: remove_rebate_tier(
        db,
        actor=actor(args),
        contract_id=args.contract_id,
        threshold_cents=parse_money(args.threshold, field="threshold"),
    ),
    ("contract", "accruals"): bind(list_accruals),
    ("contract", "spend"): lambda db, args, actor: contract_spend(db, **_period(args)),
    ("contract", "rebate-preview"): lambda db, args, actor: rebate_preview(db, **_period(args)),
    ("contract", "rebate-accrue"): lambda db, args, actor: accrue_rebate(
        db, actor=actor(args), **_period(args)
    ),
    ("contract", "spend-by-month"): bind(spend_by_month),
    ("contract", "commitment"): bind(commitment_report, today_dates=("as_of",)),
    ("contract", "shortfall-invoice"): bind(shortfall_invoice, today_dates=("as_of",)),
    ("contract", "renew"): bind(
        renew_contract,
        required_dates=("starts_on", "ends_on"),
        rename={"starts_on": "starts", "ends_on": "ends"},
    ),
    ("contract", "rebate-credit"): bind(credit_accrual, today_dates=("issued_on",)),
    ("call-off", "create"): lambda db, args, actor: create_call_off(
        db,
        actor=actor(args),
        contract_id=args.contract_id,
        required_from=parse_date(args.required_from, field="required from"),
        required_to=parse_date(args.required_to, field="required to"),
        lines=[_parse_line(value) for value in args.line],
        site_id=args.site_id,
        notes=args.notes,
    ),
    ("call-off", "show"): bind(get_call_off),
    ("call-off", "list"): bind(list_call_offs),
    ("call-off", "place"): bind(place_call_off),
    ("call-off", "fulfil"): bind(fulfil_call_off),
    ("call-off", "add-line"): bind(add_call_off_line),
    ("call-off", "remove-line"): bind(remove_call_off_line),
    ("call-off", "cancel"): bind(cancel_call_off),
    ("report", "rebate-liability"): bind(rebate_liability_report),
    ("report", "contract-expiry"): bind(expiry_report, today_dates=("as_of",)),
}

dispatch = make_dispatch(_HANDLERS)
