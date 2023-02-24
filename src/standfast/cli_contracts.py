"""CLI commands for framework contracts and call-off orders."""

from __future__ import annotations

import argparse
from collections.abc import Callable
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
from standfast.cli_args import NOT_HANDLED, date_or_today, optional_date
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
from standfast.store import Database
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


def _period_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("contract_id", type=int)
    cmd.add_argument("--from", dest="period_from", required=True, help="ISO YYYY-MM-DD")
    cmd.add_argument("--to", dest="period_to", required=True, help="ISO YYYY-MM-DD")


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    contract = sub.add_parser("contract", help="framework contracts").add_subparsers(
        dest="subcommand", required=True
    )
    create = contract.add_parser("create", help="create a draft framework contract")
    create.add_argument("--customer-id", type=int, required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--starts", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--ends", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--min-spend", default="0", help="committed minimum spend, decimal")
    create.add_argument("--min-units", type=int, default=0)
    create.add_argument("--price-list-id", type=int, help="rate card price list id")
    create.add_argument("--notes")
    for name, help_text in (
        ("show", "show one contract with rebate tiers"),
        ("activate", "activate a draft contract"),
        ("accruals", "list rebate accruals"),
    ):
        cmd = contract.add_parser(name, help=help_text)
        cmd.add_argument("contract_id", type=int)
        if name == "show":
            cmd.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    listing = contract.add_parser("list", help="list contracts")
    listing.add_argument("--customer-id", type=int)
    listing.add_argument("--status", choices=["draft", "active", "terminated", "expired"])
    listing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    terminate = contract.add_parser("terminate", help="terminate a contract")
    terminate.add_argument("contract_id", type=int)
    terminate.add_argument("--reason", required=True)
    tier = contract.add_parser("rebate-tier", help="set a rebate tier (draft only)")
    tier.add_argument("contract_id", type=int)
    tier.add_argument("--threshold", required=True, help="spend threshold, decimal")
    tier.add_argument("--rebate-bp", type=int, required=True, help="rebate bp, 500 = 5%%")
    tier_remove = contract.add_parser("rebate-tier-remove", help="remove a rebate tier")
    tier_remove.add_argument("contract_id", type=int)
    tier_remove.add_argument("--threshold", required=True, help="spend threshold, decimal")
    spend = contract.add_parser("spend", help="net spend and units in a period")
    _period_args(spend)
    spend_months = contract.add_parser("spend-by-month", help="net spend per month of term")
    spend_months.add_argument("contract_id", type=int)
    commitment = contract.add_parser("commitment", help="commitment pace report")
    commitment.add_argument("contract_id", type=int)
    commitment.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    preview = contract.add_parser("rebate-preview", help="preview a period rebate")
    _period_args(preview)
    accrue = contract.add_parser("rebate-accrue", help="accrue a period rebate")
    _period_args(accrue)
    shortfall = contract.add_parser(
        "shortfall-invoice", help="draft invoice for unmet minimum spend (after term)"
    )
    shortfall.add_argument("contract_id", type=int)
    shortfall.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    renew = contract.add_parser("renew", help="clone into a new draft term, tiers included")
    renew.add_argument("contract_id", type=int)
    renew.add_argument("--starts", required=True, help="ISO YYYY-MM-DD")
    renew.add_argument("--ends", required=True, help="ISO YYYY-MM-DD")
    renew.add_argument("--title")
    credit = contract.add_parser("rebate-credit", help="credit an accrual against an invoice")
    credit.add_argument("accrual_id", type=int)
    credit.add_argument("--invoice-id", type=int, required=True)
    credit.add_argument("--issued-on", help="ISO YYYY-MM-DD (default: today)")

    call_off = sub.add_parser("call-off", help="call-off orders").add_subparsers(
        dest="subcommand", required=True
    )
    co_create = call_off.add_parser("create", help="create a draft call-off")
    co_create.add_argument("--contract-id", type=int, required=True)
    co_create.add_argument("--required-from", required=True, help="ISO YYYY-MM-DD")
    co_create.add_argument("--required-to", required=True, help="ISO YYYY-MM-DD")
    co_create.add_argument(
        "--line", action="append", required=True, metavar="SKU:QUANTITY", help="repeatable"
    )
    co_create.add_argument("--site-id", type=int)
    co_create.add_argument("--notes")
    for name, help_text in (
        ("show", "show one call-off"),
        ("place", "place a draft call-off"),
        ("fulfil", "fulfil into a draft hire"),
    ):
        cmd = call_off.add_parser(name, help=help_text)
        cmd.add_argument("order_id", type=int)
    co_line = call_off.add_parser("add-line", help="add/increase a draft call-off line")
    co_line.add_argument("order_id", type=int)
    co_line.add_argument("--sku", required=True)
    co_line.add_argument("--quantity", type=int, required=True)
    co_remove = call_off.add_parser("remove-line", help="remove a draft call-off line")
    co_remove.add_argument("order_id", type=int)
    co_remove.add_argument("--sku", required=True)
    co_cancel = call_off.add_parser("cancel", help="cancel a call-off")
    co_cancel.add_argument("order_id", type=int)
    co_cancel.add_argument("--reason", required=True)
    co_list = call_off.add_parser("list", help="list call-offs")
    co_list.add_argument("--contract-id", type=int)
    co_list.add_argument("--status", choices=["draft", "placed", "fulfilled", "cancelled"])


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    expiry = report.add_parser("contract-expiry", help="contracts expiring soon or expired")
    expiry.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    expiry.add_argument("--within-days", type=int, default=90)
    report.add_parser("rebate-liability", help="accrued uncredited rebates owed")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "contract":
        if subcommand == "create":
            return create_contract(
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
            )
        if subcommand == "show":
            return get_contract(db, args.contract_id, as_of=optional_date(args.as_of, "as-of"))
        if subcommand == "list":
            return list_contracts(
                db,
                customer_id=args.customer_id,
                status=args.status,
                as_of=optional_date(args.as_of, "as-of"),
            )
        if subcommand == "activate":
            return activate_contract(db, actor=actor(args), contract_id=args.contract_id)
        if subcommand == "terminate":
            return terminate_contract(
                db, actor=actor(args), contract_id=args.contract_id, reason=args.reason
            )
        if subcommand == "rebate-tier":
            return set_rebate_tier(
                db,
                actor=actor(args),
                contract_id=args.contract_id,
                threshold_cents=parse_money(args.threshold, field="threshold"),
                rebate_basis_points=args.rebate_bp,
            )
        if subcommand == "rebate-tier-remove":
            return remove_rebate_tier(
                db,
                actor=actor(args),
                contract_id=args.contract_id,
                threshold_cents=parse_money(args.threshold, field="threshold"),
            )
        if subcommand == "accruals":
            return list_accruals(db, contract_id=args.contract_id)
        if subcommand in ("spend", "rebate-preview", "rebate-accrue"):
            period = {
                "contract_id": args.contract_id,
                "period_start": parse_date(args.period_from, field="period start"),
                "period_end": parse_date(args.period_to, field="period end"),
            }
            if subcommand == "spend":
                return contract_spend(db, **period)
            if subcommand == "rebate-preview":
                return rebate_preview(db, **period)
            return accrue_rebate(db, actor=actor(args), **period)
        if subcommand == "spend-by-month":
            return spend_by_month(db, contract_id=args.contract_id)
        if subcommand == "commitment":
            return commitment_report(
                db, contract_id=args.contract_id, as_of=date_or_today(args.as_of, "as-of")
            )
        if subcommand == "shortfall-invoice":
            return shortfall_invoice(
                db,
                actor=actor(args),
                contract_id=args.contract_id,
                as_of=date_or_today(args.as_of, "as-of"),
            )
        if subcommand == "renew":
            return renew_contract(
                db,
                actor=actor(args),
                contract_id=args.contract_id,
                starts_on=parse_date(args.starts, field="start date"),
                ends_on=parse_date(args.ends, field="end date"),
                title=args.title,
            )
        if subcommand == "rebate-credit":
            return credit_accrual(
                db,
                actor=actor(args),
                accrual_id=args.accrual_id,
                invoice_id=args.invoice_id,
                issued_on=date_or_today(args.issued_on, "issued-on"),
            )
    if command == "call-off":
        if subcommand == "create":
            return create_call_off(
                db,
                actor=actor(args),
                contract_id=args.contract_id,
                required_from=parse_date(args.required_from, field="required from"),
                required_to=parse_date(args.required_to, field="required to"),
                lines=[_parse_line(value) for value in args.line],
                site_id=args.site_id,
                notes=args.notes,
            )
        if subcommand == "show":
            return get_call_off(db, args.order_id)
        if subcommand == "list":
            return list_call_offs(db, contract_id=args.contract_id, status=args.status)
        if subcommand == "place":
            return place_call_off(db, actor=actor(args), order_id=args.order_id)
        if subcommand == "fulfil":
            return fulfil_call_off(db, actor=actor(args), order_id=args.order_id)
        if subcommand == "add-line":
            return add_call_off_line(
                db,
                actor=actor(args),
                order_id=args.order_id,
                sku=args.sku,
                quantity=args.quantity,
            )
        if subcommand == "remove-line":
            return remove_call_off_line(db, actor=actor(args), order_id=args.order_id, sku=args.sku)
        if subcommand == "cancel":
            return cancel_call_off(
                db, actor=actor(args), order_id=args.order_id, reason=args.reason
            )
    if command == "report" and subcommand == "rebate-liability":
        return rebate_liability_report(db)
    if command == "report" and subcommand == "contract-expiry":
        return expiry_report(
            db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
        )
    return NOT_HANDLED
