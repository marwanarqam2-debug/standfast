"""CLI commands for pricing: price lists, discounts, bulk adjustment."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import (
    NOT_HANDLED,
    CommandSpec,
    add_group,
    date_or_today,
    id_arg,
    int_arg,
    optional_date,
    text_arg,
)
from standfast.money import parse_money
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
from standfast.store import Database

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


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "pricing", "price lists, discounts and rate changes", _PRICING_COMMANDS)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    if args.command != "pricing":
        return NOT_HANDLED
    if args.subcommand == "list-create":
        return create_price_list(
            db,
            actor=actor(args),
            name=args.name,
            valid_from=optional_date(args.valid_from, "valid from"),
            valid_to=optional_date(args.valid_to, "valid to"),
            notes=args.notes,
        )
    if args.subcommand == "lists":
        return list_price_lists(db, status=args.status)
    if args.subcommand == "list-show":
        return get_price_list(db, args.price_list_id)
    if args.subcommand == "list-status":
        return set_price_list_status(
            db, actor=actor(args), price_list_id=args.price_list_id, status=args.status
        )
    if args.subcommand == "item-set":
        return set_price_list_item(
            db,
            actor=actor(args),
            price_list_id=args.price_list_id,
            sku=args.sku,
            weekly_rate_cents=parse_money(args.weekly_rate, field="weekly rate"),
            reason=args.reason,
        )
    if args.subcommand == "item-remove":
        return remove_price_list_item(
            db,
            actor=actor(args),
            price_list_id=args.price_list_id,
            sku=args.sku,
            reason=args.reason,
        )
    if args.subcommand == "history":
        return price_history(db, sku=args.sku, price_list_id=args.price_list_id)
    if args.subcommand == "customer":
        return set_customer_pricing(
            db,
            actor=actor(args),
            customer_id=args.customer_id,
            pricing_tier=args.tier,
            discount_basis_points=args.discount_bp,
            price_list_id=args.price_list_id,
            clear_price_list=args.clear_price_list,
        )
    if args.subcommand == "duration-discount":
        return set_duration_discount(
            db,
            actor=actor(args),
            min_weeks=args.min_weeks,
            discount_basis_points=args.discount_bp,
            label=args.label,
        )
    if args.subcommand == "duration-discount-remove":
        return remove_duration_discount(db, actor=actor(args), min_weeks=args.min_weeks)
    if args.subcommand == "duration-discounts":
        return list_duration_discounts(db)
    if args.subcommand == "bulk-adjust":
        return bulk_adjust_rates(
            db,
            actor=actor(args),
            change_basis_points=args.change_bp,
            price_list_id=args.price_list_id,
            reason=args.reason,
            dry_run=args.dry_run,
        )
    if args.subcommand == "list-validity":
        return update_price_list_validity(
            db,
            actor=actor(args),
            price_list_id=args.price_list_id,
            valid_from=optional_date(args.valid_from, "valid from"),
            valid_to=optional_date(args.valid_to, "valid to"),
            clear_valid_from=args.clear_valid_from,
            clear_valid_to=args.clear_valid_to,
        )
    if args.subcommand == "list-clone":
        return clone_price_list(
            db, actor=actor(args), price_list_id=args.price_list_id, name=args.name
        )
    if args.subcommand == "resolve":
        return preview_rate(
            db,
            customer_id=args.customer_id,
            sku=args.sku,
            on_date=date_or_today(args.date, "date"),
            weeks=args.weeks,
            explicit_rate_cents=(
                parse_money(args.weekly_rate, field="weekly rate")
                if args.weekly_rate is not None
                else None
            ),
        )
    if args.subcommand == "tiers":
        return customer_tier_report(db)
    if args.subcommand == "margin":
        return margin_report(db, price_list_id=args.price_list_id)
    return NOT_HANDLED
