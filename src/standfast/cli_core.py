"""CLI commands for customers, sites, components, stock and hires.

The original command groups, split from :mod:`standfast.cli` when the
parser outgrew one module. Same contract as every CLI group:
``register`` adds subcommands, ``dispatch`` answers its own or
returns :data:`NOT_HANDLED`.
"""

from __future__ import annotations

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

_CUSTOMER_ID: tuple[str, dict[str, Any]] = id_arg("customer_id")
_HIRE_ID: tuple[str, dict[str, Any]] = id_arg("hire_id")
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
            text_arg("--name", required=True),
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
            int_arg("--payment-terms-days"),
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
            int_arg("--customer-id", required=True),
            text_arg("--name", required=True),
            ("--address", {}),
            ("--access-notes", {}),
        ),
    ),
    ("list", "list sites", (int_arg("--customer-id"),)),
)

_COMPONENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a component",
        (
            text_arg("--sku", required=True),
            text_arg("--name", required=True),
            text_arg("--category", required=True),
            int_arg("--stock", default=0),
            ("--weekly-rate", {"default": "0"}),
            ("--replacement-cost", {"default": "0"}),
            int_arg("--weight-grams", default=0),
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
        (_SKU_ARG, int_arg("--delta", required=True), reason_arg()),
    ),
    (
        "repair",
        "return damaged units to stock",
        (_SKU_ARG, int_arg("--quantity", required=True)),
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
            int_arg("--weight-grams"),
            int_arg("--volume-litres"),
            int_arg("--reorder-point"),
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
        (_SKU_ARG, int_arg("--quantity", required=True)),
    ),
)

_STOCK_COMMANDS: tuple[CommandSpec, ...] = (
    ("list", "all components with availability", ()),
    (
        "low",
        "components at or below an availability threshold",
        (int_arg("--threshold", default=0),),
    ),
)

_HIRE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft hire",
        (
            int_arg("--customer-id", required=True),
            int_arg("--site-id"),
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
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            ("--weekly-rate", {"help": "override the catalogue weekly rate"}),
        ),
    ),
    (
        "remove-line",
        "remove a line from a draft hire",
        (_HIRE_ID, text_arg("--sku", required=True)),
    ),
    ("show", "show a hire with its lines", (_HIRE_ID,)),
    (
        "list",
        "list hires",
        (("--status", {}), int_arg("--customer-id")),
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
            text_arg("--sku", required=True),
            int_arg("--returned", default=0),
            int_arg("--damaged", default=0),
            int_arg("--lost", default=0),
            ("--date", {"help": "return date, ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "extend",
        "extend the expected end date (audited)",
        (
            _HIRE_ID,
            ("--expected-end", {"required": True, "help": "new ISO end date"}),
            reason_arg(),
        ),
    ),
    (
        "vary-line",
        "set a line quantity, 0 removes (draft/reserved)",
        (
            _HIRE_ID,
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            reason_arg(),
        ),
    ),
    (
        "early-credit",
        "credit for finishing before the expected end",
        (_HIRE_ID, ("--actual-end", {"required": True, "help": "ISO date"})),
    ),
    ("variations", "extension/variation audit history", (_HIRE_ID,)),
)


def _create_customer(db: Any, args: Any, actor: Any) -> Any:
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


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("customer", "add"): _create_customer,
    ("customer", "list"): bind(list_customers),
    ("customer", "show"): bind(get_customer),
    ("customer", "update"): bind(
        update_customer,
        optional_money_params=("credit_limit_cents",),
        rename={"credit_limit_cents": "credit_limit"},
    ),
    ("customer", "status"): bind(set_customer_status),
    ("site", "add"): bind(create_site),
    ("site", "list"): bind(list_sites),
    ("component", "add"): bind(
        create_component,
        money=("weekly_hire_rate_cents", "replacement_cost_cents"),
        rename={
            "stock_total": "stock",
            "weekly_hire_rate_cents": "weekly_rate",
            "replacement_cost_cents": "replacement_cost",
        },
    ),
    ("component", "list"): bind(list_components),
    ("component", "show"): bind(get_component),
    ("component", "adjust"): bind(adjust_stock),
    ("component", "repair"): bind(repair_stock),
    ("component", "update"): bind(
        update_component,
        optional_money_params=("weekly_hire_rate_cents", "replacement_cost_cents"),
        rename={
            "weekly_hire_rate_cents": "weekly_rate",
            "replacement_cost_cents": "replacement_cost",
        },
    ),
    ("component", "status"): bind(set_component_status),
    ("component", "reorder-point"): bind(set_reorder_point, rename={"reorder_point": "quantity"}),
    ("stock", "list"): bind(stock_report),
    ("stock", "low"): bind(low_stock),
    ("hire", "create"): bind(
        create_hire,
        required_dates=("start_date", "expected_end_date"),
        money=("deposit_cents",),
        rename={
            "start_date": "start",
            "expected_end_date": "expected_end",
            "deposit_cents": "deposit",
        },
    ),
    ("hire", "add-line"): bind(
        add_line,
        optional_money_params=("weekly_rate_cents",),
        rename={"weekly_rate_cents": "weekly_rate"},
    ),
    ("hire", "remove-line"): _remove_line,
    ("hire", "show"): bind(get_hire),
    ("hire", "list"): bind(list_hires),
    ("hire", "reserve"): bind(reserve_hire),
    ("hire", "dispatch"): bind(dispatch_hire),
    ("hire", "cancel"): bind(cancel_hire),
    ("hire", "close"): bind(close_hire),
    ("hire", "return"): bind(return_items, dates=("return_date",), rename={"return_date": "date"}),
    ("hire", "extend"): bind(
        extend_hire,
        required_dates=("new_expected_end",),
        rename={"new_expected_end": "expected_end"},
    ),
    ("hire", "vary-line"): bind(vary_line_quantity),
    ("hire", "early-credit"): bind(early_offhire_credit, required_dates=("actual_end",)),
    ("hire", "variations"): bind(variation_history),
    ("hire", "quote"): _hire_quote,
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("customer", "manage customers", _CUSTOMER_COMMANDS),
        ("site", "manage customer sites", _SITE_COMMANDS),
        ("component", "manage the component catalogue", _COMPONENT_COMMANDS),
        ("stock", "stock reports", _STOCK_COMMANDS),
        ("hire", "manage hire contracts", _HIRE_COMMANDS),
    ),
    reports=None,
    handlers=_HANDLERS,
)
