"""CLI commands for customers, sites, components, stock and hires.

The original command groups, split from :mod:`standfast.cli` when the
parser outgrew one module. Same contract as every CLI group:
``register`` adds subcommands, ``dispatch`` answers its own or
returns :data:`NOT_HANDLED`.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.analytics.core import low_stock, stock_report
from standfast.billing import quote_hire
from standfast.catalogue import (
    adjust_stock,
    create_component,
    create_customer,
    create_site,
    get_component,
    get_customer,
    list_components,
    list_customers,
    list_sites,
    repair_stock,
    set_component_status,
    set_customer_status,
    set_reorder_point,
    update_component,
    update_customer,
)
from standfast.cli_args import optional_date
from standfast.hire_returns import return_items
from standfast.hire_variations import (
    early_offhire_credit,
    extend_hire,
    variation_history,
    vary_line_quantity,
)
from standfast.hires import (
    add_line,
    cancel_hire,
    close_hire,
    create_hire,
    dispatch_hire,
    get_hire,
    list_hires,
    remove_line,
    reserve_hire,
)
from standfast.money import parse_money
from standfast.settings import default_payment_terms_days
from standfast.store import Database
from standfast.validate import parse_date

NOT_HANDLED = object()


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    customer = sub.add_parser("customer", help="manage customers").add_subparsers(
        dest="subcommand", required=True
    )
    add = customer.add_parser("add", help="add a customer")
    add.add_argument("--name", required=True)
    add.add_argument("--contact-name")
    add.add_argument("--email")
    add.add_argument("--phone")
    add.add_argument("--address")
    add.add_argument("--credit-limit", default="0", help="decimal amount; 0 means no limit set")
    add.add_argument("--payment-terms-days", type=int, help="days to due (default: settings)")
    listing = customer.add_parser("list", help="list customers")
    listing.add_argument("--status")
    show = customer.add_parser("show", help="show one customer")
    show.add_argument("customer_id", type=int)
    update = customer.add_parser("update", help="update customer fields (empty clears)")
    update.add_argument("customer_id", type=int)
    update.add_argument("--name")
    update.add_argument("--contact-name")
    update.add_argument("--email")
    update.add_argument("--phone")
    update.add_argument("--address")
    update.add_argument("--credit-limit", help="decimal amount")
    update.add_argument("--payment-terms-days", type=int)
    status = customer.add_parser("status", help="set a customer's status")
    status.add_argument("customer_id", type=int)
    status.add_argument("status", choices=["active", "on_hold", "closed"])
    statement = customer.add_parser("statement", help="invoices, payments and balance")
    statement.add_argument("customer_id", type=int)
    statement.add_argument("--as-of", help="statement as it stood on this ISO date")

    site = sub.add_parser("site", help="manage customer sites").add_subparsers(
        dest="subcommand", required=True
    )
    add = site.add_parser("add", help="add a site")
    add.add_argument("--customer-id", type=int, required=True)
    add.add_argument("--name", required=True)
    add.add_argument("--address")
    add.add_argument("--access-notes")
    listing = site.add_parser("list", help="list sites")
    listing.add_argument("--customer-id", type=int)

    component = sub.add_parser("component", help="manage the component catalogue").add_subparsers(
        dest="subcommand", required=True
    )
    add = component.add_parser("add", help="add a component")
    add.add_argument("--sku", required=True)
    add.add_argument("--name", required=True)
    add.add_argument("--category", required=True)
    add.add_argument("--stock", type=int, default=0)
    add.add_argument("--weekly-rate", default="0")
    add.add_argument("--replacement-cost", default="0")
    add.add_argument("--weight-grams", type=int, default=0)
    add.add_argument("--volume-litres", type=int, default=0, help="0 = unrecorded")
    add.add_argument(
        "--reorder-point",
        type=int,
        default=0,
        help="availability level that triggers reorder suggestions",
    )
    add.add_argument("--description")
    listing = component.add_parser("list", help="list components with availability")
    listing.add_argument("--category")
    show = component.add_parser("show", help="show one component")
    show.add_argument("sku")
    adjust = component.add_parser("adjust", help="receive or write off stock")
    adjust.add_argument("sku")
    adjust.add_argument("--delta", type=int, required=True)
    adjust.add_argument("--reason", required=True)
    repair = component.add_parser("repair", help="return damaged units to stock")
    repair.add_argument("sku")
    repair.add_argument("--quantity", type=int, required=True)
    update = component.add_parser("update", help="update catalogue fields (not stock)")
    update.add_argument("sku")
    update.add_argument("--name")
    update.add_argument("--category")
    update.add_argument("--description")
    update.add_argument("--weekly-rate", help="decimal amount")
    update.add_argument("--replacement-cost", help="decimal amount")
    update.add_argument("--weight-grams", type=int)
    update.add_argument("--volume-litres", type=int)
    update.add_argument("--reorder-point", type=int)
    comp_status = component.add_parser("status", help="retire or reactivate a component")
    comp_status.add_argument("sku")
    comp_status.add_argument("status", choices=["active", "retired"])
    reorder = component.add_parser(
        "reorder-point", help="set the reorder point (0 = not configured)"
    )
    reorder.add_argument("sku")
    reorder.add_argument("--quantity", type=int, required=True)

    stock = sub.add_parser("stock", help="stock reports").add_subparsers(
        dest="subcommand", required=True
    )
    stock.add_parser("list", help="all components with availability")
    low = stock.add_parser("low", help="components at or below an availability threshold")
    low.add_argument("--threshold", type=int, default=0)

    hire = sub.add_parser("hire", help="manage hire contracts").add_subparsers(
        dest="subcommand", required=True
    )
    create = hire.add_parser("create", help="create a draft hire")
    create.add_argument("--customer-id", type=int, required=True)
    create.add_argument("--site-id", type=int)
    create.add_argument("--start", required=True, help="ISO date YYYY-MM-DD")
    create.add_argument("--expected-end", required=True, help="ISO date YYYY-MM-DD")
    create.add_argument("--deposit", default="0")
    create.add_argument("--contract-id", type=int, help="framework contract id")
    create.add_argument("--notes")
    line = hire.add_parser("add-line", help="add a component line")
    line.add_argument("hire_id", type=int)
    line.add_argument("--sku", required=True)
    line.add_argument("--quantity", type=int, required=True)
    line.add_argument("--weekly-rate", help="override the catalogue weekly rate")
    remove = hire.add_parser("remove-line", help="remove a line from a draft hire")
    remove.add_argument("hire_id", type=int)
    remove.add_argument("--sku", required=True)
    show = hire.add_parser("show", help="show a hire with its lines")
    show.add_argument("hire_id", type=int)
    listing = hire.add_parser("list", help="list hires")
    listing.add_argument("--status")
    listing.add_argument("--customer-id", type=int)
    for name, help_text in (
        ("reserve", "reserve stock for a draft hire"),
        ("dispatch", "send a reserved hire out"),
        ("cancel", "cancel a draft or reserved hire"),
        ("close", "close an off-hired hire"),
        ("quote", "quote the hire for its expected period"),
    ):
        cmd = hire.add_parser(name, help=help_text)
        cmd.add_argument("hire_id", type=int)
    ret = hire.add_parser("return", help="account for returned, damaged or lost units")
    ret.add_argument("hire_id", type=int)
    ret.add_argument("--sku", required=True)
    ret.add_argument("--returned", type=int, default=0)
    ret.add_argument("--damaged", type=int, default=0)
    ret.add_argument("--lost", type=int, default=0)
    ret.add_argument("--date", help="return date, ISO YYYY-MM-DD (default: today)")
    extend = hire.add_parser("extend", help="extend the expected end date (audited)")
    extend.add_argument("hire_id", type=int)
    extend.add_argument("--expected-end", required=True, help="new ISO end date")
    extend.add_argument("--reason", required=True)
    vary = hire.add_parser("vary-line", help="set a line quantity, 0 removes (draft/reserved)")
    vary.add_argument("hire_id", type=int)
    vary.add_argument("--sku", required=True)
    vary.add_argument("--quantity", type=int, required=True)
    vary.add_argument("--reason", required=True)
    credit = hire.add_parser("early-credit", help="credit for finishing before the expected end")
    credit.add_argument("hire_id", type=int)
    credit.add_argument("--actual-end", required=True, help="ISO date")
    variations = hire.add_parser("variations", help="extension/variation audit history")
    variations.add_argument("hire_id", type=int)


def dispatch(db: Database, args: argparse.Namespace, actor: Callable[[Any], str]) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "customer":
        if subcommand == "add":
            return create_customer(
                db,
                actor=actor(args),
                name=args.name,
                contact_name=args.contact_name,
                email=args.email,
                phone=args.phone,
                address=args.address,
                credit_limit_cents=parse_money(args.credit_limit, field="credit limit"),
                payment_terms_days=(
                    args.payment_terms_days
                    if args.payment_terms_days is not None
                    else default_payment_terms_days(db)
                ),
            )
        if subcommand == "list":
            return list_customers(db, status=args.status)
        if subcommand == "show":
            return get_customer(db, args.customer_id)
        if subcommand == "update":
            return update_customer(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                name=args.name,
                contact_name=args.contact_name,
                email=args.email,
                phone=args.phone,
                address=args.address,
                credit_limit_cents=(
                    parse_money(args.credit_limit, field="credit limit")
                    if args.credit_limit is not None
                    else None
                ),
                payment_terms_days=args.payment_terms_days,
            )
        if subcommand == "status":
            return set_customer_status(
                db, actor=actor(args), customer_id=args.customer_id, status=args.status
            )

    if command == "site":
        if subcommand == "add":
            return create_site(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                name=args.name,
                address=args.address,
                access_notes=args.access_notes,
            )
        if subcommand == "list":
            return list_sites(db, customer_id=args.customer_id)

    if command == "component":
        if subcommand == "add":
            return create_component(
                db,
                actor=actor(args),
                sku=args.sku,
                name=args.name,
                category=args.category,
                stock_total=args.stock,
                weekly_hire_rate_cents=parse_money(args.weekly_rate, field="weekly rate"),
                replacement_cost_cents=parse_money(args.replacement_cost, field="replacement cost"),
                weight_grams=args.weight_grams,
                volume_litres=args.volume_litres,
                reorder_point=args.reorder_point,
                description=args.description,
            )
        if subcommand == "list":
            return list_components(db, category=args.category)
        if subcommand == "show":
            return get_component(db, args.sku)
        if subcommand == "adjust":
            return adjust_stock(
                db, actor=actor(args), sku=args.sku, delta=args.delta, reason=args.reason
            )
        if subcommand == "repair":
            return repair_stock(db, actor=actor(args), sku=args.sku, quantity=args.quantity)
        if subcommand == "update":
            return update_component(
                db,
                actor=actor(args),
                sku=args.sku,
                name=args.name,
                category=args.category,
                description=args.description,
                weekly_hire_rate_cents=(
                    parse_money(args.weekly_rate, field="weekly rate")
                    if args.weekly_rate is not None
                    else None
                ),
                replacement_cost_cents=(
                    parse_money(args.replacement_cost, field="replacement cost")
                    if args.replacement_cost is not None
                    else None
                ),
                weight_grams=args.weight_grams,
                volume_litres=args.volume_litres,
                reorder_point=args.reorder_point,
            )
        if subcommand == "status":
            return set_component_status(db, actor=actor(args), sku=args.sku, status=args.status)
        if subcommand == "reorder-point":
            return set_reorder_point(
                db, actor=actor(args), sku=args.sku, reorder_point=args.quantity
            )

    if command == "stock":
        if subcommand == "list":
            return stock_report(db)
        if subcommand == "low":
            return low_stock(db, threshold=args.threshold)

    if command == "hire":
        if subcommand == "create":
            return create_hire(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                site_id=args.site_id,
                start_date=parse_date(args.start, field="start date"),
                expected_end_date=parse_date(args.expected_end, field="expected end date"),
                deposit_cents=parse_money(args.deposit, field="deposit"),
                notes=args.notes,
                contract_id=args.contract_id,
            )
        if subcommand == "add-line":
            return add_line(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                sku=args.sku,
                quantity=args.quantity,
                weekly_rate_cents=(
                    parse_money(args.weekly_rate, field="weekly rate")
                    if args.weekly_rate is not None
                    else None
                ),
            )
        if subcommand == "remove-line":
            remove_line(db, actor=actor(args), hire_id=args.hire_id, sku=args.sku)
            return {"hire_id": args.hire_id, "removed_sku": args.sku.upper()}
        if subcommand == "show":
            return get_hire(db, args.hire_id)
        if subcommand == "list":
            return list_hires(db, status=args.status, customer_id=args.customer_id)
        if subcommand == "reserve":
            return reserve_hire(db, actor=actor(args), hire_id=args.hire_id)
        if subcommand == "dispatch":
            return dispatch_hire(db, actor=actor(args), hire_id=args.hire_id)
        if subcommand == "cancel":
            return cancel_hire(db, actor=actor(args), hire_id=args.hire_id)
        if subcommand == "close":
            return close_hire(db, actor=actor(args), hire_id=args.hire_id)
        if subcommand == "return":
            return return_items(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                sku=args.sku,
                returned=args.returned,
                damaged=args.damaged,
                lost=args.lost,
                return_date=optional_date(args.date, "return date"),
            )
        if subcommand == "extend":
            return extend_hire(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                new_expected_end=parse_date(args.expected_end, field="expected end date"),
                reason=args.reason,
            )
        if subcommand == "vary-line":
            return vary_line_quantity(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                sku=args.sku,
                quantity=args.quantity,
                reason=args.reason,
            )
        if subcommand == "early-credit":
            return early_offhire_credit(
                db,
                hire_id=args.hire_id,
                actual_end=parse_date(args.actual_end, field="actual end date"),
            )
        if subcommand == "variations":
            return variation_history(db, hire_id=args.hire_id)
        if subcommand == "quote":
            hire = get_hire(db, args.hire_id)
            quote = quote_hire(
                [
                    (str(line["sku"]), int(line["quantity"]), int(line["weekly_rate_cents"]))
                    for line in hire["lines"]
                ],
                start=date.fromisoformat(str(hire["start_date"])),
                end=date.fromisoformat(str(hire["expected_end_date"])),
                deposit_cents=int(hire["deposit_cents"]),
            )
            return {
                "hire_id": args.hire_id,
                "reference": hire["reference"],
                "weeks": quote.weeks,
                "hire_total_cents": quote.hire_total_cents,
                "deposit_cents": quote.deposit_cents,
                "total_due_cents": quote.total_due_cents,
                "lines": [
                    {
                        "sku": line.sku,
                        "quantity": line.quantity,
                        "weekly_rate_cents": line.weekly_rate_cents,
                        "amount_cents": line.amount_cents,
                    }
                    for line in quote.lines
                ],
            }
    return NOT_HANDLED
