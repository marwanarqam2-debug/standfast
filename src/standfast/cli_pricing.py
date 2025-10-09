"""CLI commands for pricing: price lists, discounts, bulk adjustment."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.pricing import (
    create_price_list,
    get_price_list,
    list_price_lists,
    price_history,
    remove_price_list_item,
    set_customer_pricing,
    set_price_list_item,
    set_price_list_status,
    update_price_list_validity,
)
from standfast.pricing_reports import bulk_adjust_rates, customer_tier_report, margin_report
from standfast.pricing_resolve import (
    clone_price_list,
    list_duration_discounts,
    preview_rate,
    remove_duration_discount,
    set_duration_discount,
)

_PRICING_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "list-create",
        "create a draft price list",
        (
            text_arg("--name", required=True),
            ("--valid-from", {"help": "ISO date"}),
            ("--valid-to", {"help": "ISO date"}),
            ("--notes", {}),
        ),
    ),
    ("lists", "list price lists", (("--status", {"choices": ["draft", "active", "archived"]}),)),
    ("list-show", "show a price list with items", (id_arg("price_list_id"),)),
    (
        "list-status",
        "draft/active/archived",
        (
            id_arg("price_list_id"),
            ("status", {"choices": ["draft", "active", "archived"]}),
        ),
    ),
    (
        "item-set",
        "set a component rate on a list",
        (
            id_arg("price_list_id"),
            text_arg("--sku", required=True),
            ("--weekly-rate", {"required": True, "help": "decimal amount"}),
            ("--reason", {"default": "manual"}),
        ),
    ),
    (
        "item-remove",
        "remove a component rate",
        (
            id_arg("price_list_id"),
            text_arg("--sku", required=True),
            ("--reason", {"default": "manual"}),
        ),
    ),
    ("history", "rate change history", (("--sku", {}), int_arg("--price-list-id"))),
    (
        "customer",
        "assign tier, discount and price list to a customer",
        (
            id_arg("customer_id"),
            ("--tier", {"choices": ["standard", "trade", "contract", "partner"]}),
            ("--discount-bp", {"type": int, "help": "basis points, 1000 = 10%%"}),
            int_arg("--price-list-id"),
            ("--clear-price-list", {"action": "store_true"}),
        ),
    ),
    (
        "duration-discount",
        "set a duration discount threshold",
        (
            int_arg("--min-weeks", required=True),
            int_arg("--discount-bp", required=True),
            ("--label", {}),
        ),
    ),
    (
        "duration-discount-remove",
        "remove a duration discount",
        (int_arg("--min-weeks", required=True),),
    ),
    ("duration-discounts", "list duration discounts", ()),
    (
        "bulk-adjust",
        "move rates by signed basis points (dry-run previews)",
        (
            ("--change-bp", {"type": int, "required": True, "help": "e.g. 500 = +5%%"}),
            ("--price-list-id", {"type": int, "help": "omit for standard rates"}),
            ("--reason", {"default": "bulk adjustment"}),
            ("--dry-run", {"action": "store_true"}),
        ),
    ),
    (
        "list-validity",
        "move a list validity window",
        (
            id_arg("price_list_id"),
            ("--valid-from", {"help": "ISO date"}),
            ("--valid-to", {"help": "ISO date"}),
            ("--clear-valid-from", {"action": "store_true"}),
            ("--clear-valid-to", {"action": "store_true"}),
        ),
    ),
    (
        "list-clone",
        "copy a list into a new draft",
        (id_arg("price_list_id"), text_arg("--name", required=True)),
    ),
    (
        "resolve",
        "preview a resolved rate, writing nothing",
        (
            int_arg("--customer-id", required=True),
            text_arg("--sku", required=True),
            int_arg("--weeks", default=1),
            ("--date", {"help": "ISO date, default today"}),
            ("--weekly-rate", {"help": "explicit rate override"}),
        ),
    ),
    ("tiers", "customers by pricing tier", ()),
    ("margin", "rate vs replacement cost payback", (int_arg("--price-list-id"),)),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("pricing", "list-create"): bind(create_price_list, dates=("valid_from", "valid_to")),
    ("pricing", "lists"): bind(list_price_lists),
    ("pricing", "list-show"): bind(get_price_list),
    ("pricing", "list-status"): bind(set_price_list_status),
    ("pricing", "item-set"): bind(
        set_price_list_item,
        money=("weekly_rate_cents",),
        rename={"weekly_rate_cents": "weekly_rate"},
    ),
    ("pricing", "item-remove"): bind(remove_price_list_item),
    ("pricing", "history"): bind(price_history),
    ("pricing", "customer"): bind(
        set_customer_pricing,
        rename={"pricing_tier": "tier", "discount_basis_points": "discount_bp"},
    ),
    ("pricing", "duration-discount"): bind(
        set_duration_discount, rename={"discount_basis_points": "discount_bp"}
    ),
    ("pricing", "duration-discount-remove"): bind(remove_duration_discount),
    ("pricing", "duration-discounts"): bind(list_duration_discounts),
    ("pricing", "bulk-adjust"): bind(
        bulk_adjust_rates, rename={"change_basis_points": "change_bp"}
    ),
    ("pricing", "list-validity"): bind(
        update_price_list_validity, dates=("valid_from", "valid_to")
    ),
    ("pricing", "list-clone"): bind(clone_price_list),
    ("pricing", "resolve"): bind(
        preview_rate,
        today_dates=("on_date",),
        optional_money_params=("explicit_rate_cents",),
        rename={"on_date": "date", "explicit_rate_cents": "weekly_rate"},
    ),
    ("pricing", "tiers"): bind(customer_tier_report),
    ("pricing", "margin"): bind(margin_report),
}

register, register_reports, dispatch = cli_module(
    groups=(("pricing", "price lists, discounts and rate changes", _PRICING_COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)
