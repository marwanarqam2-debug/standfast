"""CLI commands for customers, sites, components, stock and hires.

The original command groups, split from :mod:`standfast.cli` when the
parser outgrew one module. Same contract as every CLI group:
``register`` adds subcommands, ``dispatch`` answers its own or
returns :data:`NOT_HANDLED`.
"""

from __future__ import annotations

import argparse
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
from standfast.cli_args import CommandSpec, Handler, add_group, make_dispatch, optional_date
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
from standfast.validate import parse_date

_CUSTOMER_ID: tuple[str, dict[str, Any]] = ("customer_id", {"type": int})
_HIRE_ID: tuple[str, dict[str, Any]] = ("hire_id", {"type": int})
_SKU_ARG: tuple[str, dict[str, Any]] = ("sku", {})
_CONTACT: tuple[tuple[str, dict[str, Any]], ...] = (
    ("--contact-name", {}),
    ("--email", {}),
    ("--phone", {}),
    ("--address", {}),
)

_CUSTOMER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a customer",
        (
            ("--name", {"required": True}),
            *_CONTACT,
            ("--credit-limit", {"default": "0", "help": "decimal amount; 0 means no limit set"}),
            ("--payment-terms-days", {"type": int, "help": "days to due (default: settings)"}),
        ),
    ),
    ("list", "list customers", (("--status", {}),)),
    ("show", "show one customer", (_CUSTOMER_ID,)),
    (
        "update",
        "update customer fields (empty clears)",
        (
            _CUSTOMER_ID,
            ("--name", {}),
            *_CONTACT,
            ("--credit-limit", {"help": "decimal amount"}),
            ("--payment-terms-days", {"type": int}),
        ),
    ),
    (
        "status",
        "set a customer's status",
        (_CUSTOMER_ID, ("status", {"choices": ["active", "on_hold", "closed"]})),
    ),
    (
        "statement",
        "invoices, payments and balance",
        (_CUSTOMER_ID, ("--as-of", {"help": "statement as it stood on this ISO date"})),
    ),
)

_SITE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a site",
        (
            ("--customer-id", {"type": int, "required": True}),
            ("--name", {"required": True}),
            ("--address", {}),
            ("--access-notes", {}),
        ),
    ),
    ("list", "list sites", (("--customer-id", {"type": int}),)),
)

_COMPONENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a component",
        (
            ("--sku", {"required": True}),
            ("--name", {"required": True}),
            ("--category", {"required": True}),
            ("--stock", {"type": int, "default": 0}),
            ("--weekly-rate", {"default": "0"}),
            ("--replacement-cost", {"default": "0"}),
            ("--weight-grams", {"type": int, "default": 0}),
            ("--volume-litres", {"type": int, "default": 0, "help": "0 = unrecorded"}),
            (
                "--reorder-point",
                {
                    "type": int,
                    "default": 0,
                    "help": "availability level that triggers reorder suggestions",
                },
            ),
            ("--description", {}),
        ),
    ),
    ("list", "list components with availability", (("--category", {}),)),
    ("show", "show one component", (_SKU_ARG,)),
    (
        "adjust",
        "receive or write off stock",
        (_SKU_ARG, ("--delta", {"type": int, "required": True}), ("--reason", {"required": True})),
    ),
    (
        "repair",
        "return damaged units to stock",
        (_SKU_ARG, ("--quantity", {"type": int, "required": True})),
    ),
    (
        "update",
        "update catalogue fields (not stock)",
        (
            _SKU_ARG,
            ("--name", {}),
            ("--category", {}),
            ("--description", {}),
            ("--weekly-rate", {"help": "decimal amount"}),
            ("--replacement-cost", {"help": "decimal amount"}),
            ("--weight-grams", {"type": int}),
            ("--volume-litres", {"type": int}),
            ("--reorder-point", {"type": int}),
        ),
    ),
    (
        "status",
        "retire or reactivate a component",
        (_SKU_ARG, ("status", {"choices": ["active", "retired"]})),
    ),
    (
        "reorder-point",
        "set the reorder point (0 = not configured)",
        (_SKU_ARG, ("--quantity", {"type": int, "required": True})),
    ),
)

_STOCK_COMMANDS: tuple[CommandSpec, ...] = (
    ("list", "all components with availability", ()),
    (
        "low",
        "components at or below an availability threshold",
        (("--threshold", {"type": int, "default": 0}),),
    ),
)

_HIRE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft hire",
        (
            ("--customer-id", {"type": int, "required": True}),
            ("--site-id", {"type": int}),
            ("--start", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--expected-end", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--deposit", {"default": "0"}),
            ("--contract-id", {"type": int, "help": "framework contract id"}),
            ("--notes", {}),
        ),
    ),
    (
        "add-line",
        "add a component line",
        (
            _HIRE_ID,
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
            ("--weekly-rate", {"help": "override the catalogue weekly rate"}),
        ),
    ),
    ("remove-line", "remove a line from a draft hire", (_HIRE_ID, ("--sku", {"required": True}))),
    ("show", "show a hire with its lines", (_HIRE_ID,)),
    (
        "list",
        "list hires",
        (("--status", {}), ("--customer-id", {"type": int})),
    ),
    ("reserve", "reserve stock for a draft hire", (_HIRE_ID,)),
    ("dispatch", "send a reserved hire out", (_HIRE_ID,)),
    ("cancel", "cancel a draft or reserved hire", (_HIRE_ID,)),
    ("close", "close an off-hired hire", (_HIRE_ID,)),
    ("quote", "quote the hire for its expected period", (_HIRE_ID,)),
    (
        "return",
        "account for returned, damaged or lost units",
        (
            _HIRE_ID,
            ("--sku", {"required": True}),
            ("--returned", {"type": int, "default": 0}),
            ("--damaged", {"type": int, "default": 0}),
            ("--lost", {"type": int, "default": 0}),
            ("--date", {"help": "return date, ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "extend",
        "extend the expected end date (audited)",
        (
            _HIRE_ID,
            ("--expected-end", {"required": True, "help": "new ISO end date"}),
            ("--reason", {"required": True}),
        ),
    ),
    (
        "vary-line",
        "set a line quantity, 0 removes (draft/reserved)",
        (
            _HIRE_ID,
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
            ("--reason", {"required": True}),
        ),
    ),
    (
        "early-credit",
        "credit for finishing before the expected end",
        (_HIRE_ID, ("--actual-end", {"required": True, "help": "ISO date"})),
    ),
    ("variations", "extension/variation audit history", (_HIRE_ID,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "customer", "manage customers", _CUSTOMER_COMMANDS)
    add_group(sub, "site", "manage customer sites", _SITE_COMMANDS)
    add_group(sub, "component", "manage the component catalogue", _COMPONENT_COMMANDS)
    add_group(sub, "stock", "stock reports", _STOCK_COMMANDS)
    add_group(sub, "hire", "manage hire contracts", _HIRE_COMMANDS)


def _optional_money(value: str | None, field: str) -> int | None:
    return parse_money(value, field=field) if value is not None else None


def _remove_line(db: Any, args: Any, actor: Any) -> Any:
    remove_line(db, actor=actor(args), hire_id=args.hire_id, sku=args.sku)
    return {"hire_id": args.hire_id, "removed_sku": args.sku.upper()}


def _hire_quote(db: Any, args: Any, actor: Any) -> Any:
    del actor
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


def _hire_action(fn: Any) -> Handler:
    def run(db: Any, args: Any, actor: Any) -> Any:
        return fn(db, actor=actor(args), hire_id=args.hire_id)

    return run


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("customer", "add"): lambda db, args, actor: create_customer(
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
    ),
    ("customer", "list"): lambda db, args, actor: list_customers(db, status=args.status),
    ("customer", "show"): lambda db, args, actor: get_customer(db, args.customer_id),
    ("customer", "update"): lambda db, args, actor: update_customer(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        name=args.name,
        contact_name=args.contact_name,
        email=args.email,
        phone=args.phone,
        address=args.address,
        credit_limit_cents=_optional_money(args.credit_limit, "credit limit"),
        payment_terms_days=args.payment_terms_days,
    ),
    ("customer", "status"): lambda db, args, actor: set_customer_status(
        db, actor=actor(args), customer_id=args.customer_id, status=args.status
    ),
    ("site", "add"): lambda db, args, actor: create_site(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        name=args.name,
        address=args.address,
        access_notes=args.access_notes,
    ),
    ("site", "list"): lambda db, args, actor: list_sites(db, customer_id=args.customer_id),
    ("component", "add"): lambda db, args, actor: create_component(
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
    ),
    ("component", "list"): lambda db, args, actor: list_components(db, category=args.category),
    ("component", "show"): lambda db, args, actor: get_component(db, args.sku),
    ("component", "adjust"): lambda db, args, actor: adjust_stock(
        db, actor=actor(args), sku=args.sku, delta=args.delta, reason=args.reason
    ),
    ("component", "repair"): lambda db, args, actor: repair_stock(
        db, actor=actor(args), sku=args.sku, quantity=args.quantity
    ),
    ("component", "update"): lambda db, args, actor: update_component(
        db,
        actor=actor(args),
        sku=args.sku,
        name=args.name,
        category=args.category,
        description=args.description,
        weekly_hire_rate_cents=_optional_money(args.weekly_rate, "weekly rate"),
        replacement_cost_cents=_optional_money(args.replacement_cost, "replacement cost"),
        weight_grams=args.weight_grams,
        volume_litres=args.volume_litres,
        reorder_point=args.reorder_point,
    ),
    ("component", "status"): lambda db, args, actor: set_component_status(
        db, actor=actor(args), sku=args.sku, status=args.status
    ),
    ("component", "reorder-point"): lambda db, args, actor: set_reorder_point(
        db, actor=actor(args), sku=args.sku, reorder_point=args.quantity
    ),
    ("stock", "list"): lambda db, args, actor: stock_report(db),
    ("stock", "low"): lambda db, args, actor: low_stock(db, threshold=args.threshold),
    ("hire", "create"): lambda db, args, actor: create_hire(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        site_id=args.site_id,
        start_date=parse_date(args.start, field="start date"),
        expected_end_date=parse_date(args.expected_end, field="expected end date"),
        deposit_cents=parse_money(args.deposit, field="deposit"),
        notes=args.notes,
        contract_id=args.contract_id,
    ),
    ("hire", "add-line"): lambda db, args, actor: add_line(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        sku=args.sku,
        quantity=args.quantity,
        weekly_rate_cents=_optional_money(args.weekly_rate, "weekly rate"),
    ),
    ("hire", "remove-line"): _remove_line,
    ("hire", "show"): lambda db, args, actor: get_hire(db, args.hire_id),
    ("hire", "list"): lambda db, args, actor: list_hires(
        db, status=args.status, customer_id=args.customer_id
    ),
    ("hire", "reserve"): _hire_action(reserve_hire),
    ("hire", "dispatch"): _hire_action(dispatch_hire),
    ("hire", "cancel"): _hire_action(cancel_hire),
    ("hire", "close"): _hire_action(close_hire),
    ("hire", "return"): lambda db, args, actor: return_items(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        sku=args.sku,
        returned=args.returned,
        damaged=args.damaged,
        lost=args.lost,
        return_date=optional_date(args.date, "return date"),
    ),
    ("hire", "extend"): lambda db, args, actor: extend_hire(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        new_expected_end=parse_date(args.expected_end, field="expected end date"),
        reason=args.reason,
    ),
    ("hire", "vary-line"): lambda db, args, actor: vary_line_quantity(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        sku=args.sku,
        quantity=args.quantity,
        reason=args.reason,
    ),
    ("hire", "early-credit"): lambda db, args, actor: early_offhire_credit(
        db,
        hire_id=args.hire_id,
        actual_end=parse_date(args.actual_end, field="actual end date"),
    ),
    ("hire", "variations"): lambda db, args, actor: variation_history(db, hire_id=args.hire_id),
    ("hire", "quote"): _hire_quote,
}

dispatch = make_dispatch(_HANDLERS)
