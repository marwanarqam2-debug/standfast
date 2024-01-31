"""CLI commands for kits: bundles, availability, application, returns."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    id_arg,
    int_arg,
    make_dispatch,
    text_arg,
)
from standfast.kit_apply import (
    apply_kit_to_hire,
    apply_kit_to_quote,
    kit_price_preview,
    kit_return_completeness,
    kit_usage,
    remove_kit_from_hire,
)
from standfast.kit_reports import kit_availability, kit_availability_by_yard, kit_pick_list
from standfast.kits import (
    KIT_STATUSES,
    create_kit,
    duplicate_kit,
    get_kit,
    list_kits,
    remove_kit_item,
    set_kit_item,
    set_kit_status,
    update_kit,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "define a kit (bundle) of components",
        (
            ("--code", {"required": True, "help": "speakable kit code, e.g. TOWER-6"}),
            text_arg("--name", required=True),
            ("--description", {}),
            ("--discount-bp", {"type": int, "default": 0, "help": "0-10000 basis points"}),
        ),
    ),
    ("show", "show a kit with its items", (id_arg("kit_id"),)),
    (
        "list",
        "list kits",
        (("--status", {"choices": list(KIT_STATUSES)}),),
    ),
    (
        "update",
        "revise name, description or discount (code never changes)",
        (
            id_arg("kit_id"),
            ("--name", {}),
            ("--description", {}),
            int_arg("--discount-bp"),
        ),
    ),
    (
        "status",
        "retire or reactivate a kit",
        (id_arg("kit_id"), ("status", {"choices": list(KIT_STATUSES)})),
    ),
    (
        "item-set",
        "set one ingredient quantity",
        (
            id_arg("kit_id"),
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
        ),
    ),
    (
        "item-remove",
        "remove one ingredient",
        (id_arg("kit_id"), text_arg("--sku", required=True)),
    ),
    (
        "availability",
        "whole kits buildable now, limiting ingredients named",
        (id_arg("kit_id"),),
    ),
    (
        "pick-list",
        "what to pick for N kits, shortfalls explicit",
        (id_arg("kit_id"), int_arg("--quantity", default=1)),
    ),
    (
        "apply-hire",
        "explode kits onto a draft/reserved hire at the kit discount",
        (
            id_arg("kit_id"),
            int_arg("--hire-id", required=True),
            int_arg("--quantity", default=1),
        ),
    ),
    (
        "duplicate",
        "copy a kit recipe under a new code",
        (id_arg("kit_id"), text_arg("--code", required=True), ("--name", {})),
    ),
    (
        "price-preview",
        "what a kit would cost a customer, without applying it",
        (
            id_arg("kit_id"),
            int_arg("--customer-id", required=True),
            int_arg("--weeks", default=1),
            int_arg("--quantity", default=1),
            ("--on-date", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "remove-hire",
        "undo one kit application on a draft hire",
        (
            int_arg("--hire-id", required=True),
            int_arg("--application-id", required=True),
        ),
    ),
    (
        "apply-quote",
        "explode kits onto a draft quote at the kit discount",
        (
            id_arg("kit_id"),
            int_arg("--quote-id", required=True),
            int_arg("--quantity", default=1),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("kit-usage", "how often each kit has been applied", ()),
    (
        "kit-availability-yards",
        "whole kits buildable per yard from located stock",
        (int_arg("--kit-id", required=True),),
    ),
    (
        "kit-returns",
        "kit return completeness for a hire",
        (int_arg("--hire-id", required=True),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "kit", "kits (component bundles)", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("kit", "create"): lambda db, args, actor: create_kit(
        db,
        actor=actor(args),
        code=args.code,
        name=args.name,
        description=args.description,
        discount_bp=args.discount_bp,
    ),
    ("kit", "show"): lambda db, args, actor: get_kit(db, args.kit_id),
    ("kit", "list"): lambda db, args, actor: list_kits(db, status=args.status),
    ("kit", "update"): lambda db, args, actor: update_kit(
        db,
        actor=actor(args),
        kit_id=args.kit_id,
        name=args.name,
        description=args.description,
        discount_bp=args.discount_bp,
    ),
    ("kit", "status"): lambda db, args, actor: set_kit_status(
        db, actor=actor(args), kit_id=args.kit_id, status=args.status
    ),
    ("kit", "item-set"): lambda db, args, actor: set_kit_item(
        db, actor=actor(args), kit_id=args.kit_id, sku=args.sku, quantity=args.quantity
    ),
    ("kit", "item-remove"): lambda db, args, actor: remove_kit_item(
        db, actor=actor(args), kit_id=args.kit_id, sku=args.sku
    ),
    ("kit", "availability"): lambda db, args, actor: kit_availability(db, args.kit_id),
    ("kit", "pick-list"): lambda db, args, actor: kit_pick_list(
        db, args.kit_id, kit_quantity=args.quantity
    ),
    ("kit", "apply-hire"): lambda db, args, actor: apply_kit_to_hire(
        db, actor=actor(args), hire_id=args.hire_id, kit_id=args.kit_id, kit_quantity=args.quantity
    ),
    ("kit", "apply-quote"): lambda db, args, actor: apply_kit_to_quote(
        db,
        actor=actor(args),
        quote_id=args.quote_id,
        kit_id=args.kit_id,
        kit_quantity=args.quantity,
    ),
    ("kit", "duplicate"): lambda db, args, actor: duplicate_kit(
        db, actor=actor(args), kit_id=args.kit_id, code=args.code, name=args.name
    ),
    ("kit", "price-preview"): lambda db, args, actor: kit_price_preview(
        db,
        kit_id=args.kit_id,
        customer_id=args.customer_id,
        on_date=date_or_today(args.on_date, "on-date"),
        weeks=args.weeks,
        kit_quantity=args.quantity,
    ),
    ("kit", "remove-hire"): lambda db, args, actor: remove_kit_from_hire(
        db, actor=actor(args), hire_id=args.hire_id, application_id=args.application_id
    ),
    ("report", "kit-usage"): lambda db, args, actor: kit_usage(db),
    ("report", "kit-availability-yards"): lambda db, args, actor: kit_availability_by_yard(
        db, args.kit_id
    ),
    ("report", "kit-returns"): lambda db, args, actor: kit_return_completeness(db, args.hire_id),
}

dispatch = make_dispatch(_HANDLERS)
