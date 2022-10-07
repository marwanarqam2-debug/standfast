"""CLI commands for pricing: price lists, discounts, bulk adjustment."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import date_or_today, optional_date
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

NOT_HANDLED = object()


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    pricing = sub.add_parser(
        "pricing", help="price lists, discounts and rate changes"
    ).add_subparsers(dest="subcommand", required=True)

    create = pricing.add_parser("list-create", help="create a draft price list")
    create.add_argument("--name", required=True)
    create.add_argument("--valid-from", help="ISO date")
    create.add_argument("--valid-to", help="ISO date")
    create.add_argument("--notes")
    listing = pricing.add_parser("lists", help="list price lists")
    listing.add_argument("--status", choices=["draft", "active", "archived"])
    show = pricing.add_parser("list-show", help="show a price list with items")
    show.add_argument("price_list_id", type=int)
    status = pricing.add_parser("list-status", help="draft/active/archived")
    status.add_argument("price_list_id", type=int)
    status.add_argument("status", choices=["draft", "active", "archived"])
    item = pricing.add_parser("item-set", help="set a component rate on a list")
    item.add_argument("price_list_id", type=int)
    item.add_argument("--sku", required=True)
    item.add_argument("--weekly-rate", required=True, help="decimal amount")
    item.add_argument("--reason", default="manual")
    remove = pricing.add_parser("item-remove", help="remove a component rate")
    remove.add_argument("price_list_id", type=int)
    remove.add_argument("--sku", required=True)
    remove.add_argument("--reason", default="manual")
    history = pricing.add_parser("history", help="rate change history")
    history.add_argument("--sku")
    history.add_argument("--price-list-id", type=int)

    customer = pricing.add_parser(
        "customer", help="assign tier, discount and price list to a customer"
    )
    customer.add_argument("customer_id", type=int)
    customer.add_argument("--tier", choices=["standard", "trade", "contract", "partner"])
    customer.add_argument("--discount-bp", type=int, help="basis points, 1000 = 10%")
    customer.add_argument("--price-list-id", type=int)
    customer.add_argument("--clear-price-list", action="store_true")

    duration = pricing.add_parser("duration-discount", help="set a duration discount threshold")
    duration.add_argument("--min-weeks", type=int, required=True)
    duration.add_argument("--discount-bp", type=int, required=True)
    duration.add_argument("--label")
    duration_remove = pricing.add_parser(
        "duration-discount-remove", help="remove a duration discount"
    )
    duration_remove.add_argument("--min-weeks", type=int, required=True)
    pricing.add_parser("duration-discounts", help="list duration discounts")

    bulk = pricing.add_parser(
        "bulk-adjust", help="move rates by signed basis points (dry-run previews)"
    )
    bulk.add_argument("--change-bp", type=int, required=True, help="e.g. 500 = +5%")
    bulk.add_argument("--price-list-id", type=int, help="omit for standard rates")
    bulk.add_argument("--reason", default="bulk adjustment")
    bulk.add_argument("--dry-run", action="store_true")
    validity = pricing.add_parser("list-validity", help="move a list validity window")
    validity.add_argument("price_list_id", type=int)
    validity.add_argument("--valid-from", help="ISO date")
    validity.add_argument("--valid-to", help="ISO date")
    validity.add_argument("--clear-valid-from", action="store_true")
    validity.add_argument("--clear-valid-to", action="store_true")
    clone = pricing.add_parser("list-clone", help="copy a list into a new draft")
    clone.add_argument("price_list_id", type=int)
    clone.add_argument("--name", required=True)
    resolve = pricing.add_parser("resolve", help="preview a resolved rate, writing nothing")
    resolve.add_argument("--customer-id", type=int, required=True)
    resolve.add_argument("--sku", required=True)
    resolve.add_argument("--weeks", type=int, default=1)
    resolve.add_argument("--date", help="ISO date, default today")
    resolve.add_argument("--weekly-rate", help="explicit rate override")
    pricing.add_parser("tiers", help="customers by pricing tier")
    margin = pricing.add_parser("margin", help="rate vs replacement cost payback")
    margin.add_argument("--price-list-id", type=int)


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
