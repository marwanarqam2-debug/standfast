"""CLI commands for kits: bundles, availability, application, returns."""

from __future__ import annotations

import argparse

from standfast.cli_args import CommandSpec, Handler, add_group, add_reports, make_dispatch
from standfast.kit_apply import apply_kit_to_hire, apply_kit_to_quote, kit_return_completeness
from standfast.kit_reports import kit_availability, kit_pick_list
from standfast.kits import (
    KIT_STATUSES,
    create_kit,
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
            ("--name", {"required": True}),
            ("--description", {}),
            ("--discount-bp", {"type": int, "default": 0, "help": "0-10000 basis points"}),
        ),
    ),
    ("show", "show a kit with its items", (("kit_id", {"type": int}),)),
    (
        "list",
        "list kits",
        (("--status", {"choices": list(KIT_STATUSES)}),),
    ),
    (
        "update",
        "revise name, description or discount (code never changes)",
        (
            ("kit_id", {"type": int}),
            ("--name", {}),
            ("--description", {}),
            ("--discount-bp", {"type": int}),
        ),
    ),
    (
        "status",
        "retire or reactivate a kit",
        (("kit_id", {"type": int}), ("status", {"choices": list(KIT_STATUSES)})),
    ),
    (
        "item-set",
        "set one ingredient quantity",
        (
            ("kit_id", {"type": int}),
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
        ),
    ),
    (
        "item-remove",
        "remove one ingredient",
        (("kit_id", {"type": int}), ("--sku", {"required": True})),
    ),
    (
        "availability",
        "whole kits buildable now, limiting ingredients named",
        (("kit_id", {"type": int}),),
    ),
    (
        "pick-list",
        "what to pick for N kits, shortfalls explicit",
        (("kit_id", {"type": int}), ("--quantity", {"type": int, "default": 1})),
    ),
    (
        "apply-hire",
        "explode kits onto a draft/reserved hire at the kit discount",
        (
            ("kit_id", {"type": int}),
            ("--hire-id", {"type": int, "required": True}),
            ("--quantity", {"type": int, "default": 1}),
        ),
    ),
    (
        "apply-quote",
        "explode kits onto a draft quote at the kit discount",
        (
            ("kit_id", {"type": int}),
            ("--quote-id", {"type": int, "required": True}),
            ("--quantity", {"type": int, "default": 1}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "kit-returns",
        "kit return completeness for a hire",
        (("--hire-id", {"type": int, "required": True}),),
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
    ("report", "kit-returns"): lambda db, args, actor: kit_return_completeness(db, args.hire_id),
}

dispatch = make_dispatch(_HANDLERS)
