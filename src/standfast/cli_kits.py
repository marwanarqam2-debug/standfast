"""CLI commands for kits: bundles, availability, application, returns."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    bind,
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
    ("kit", "create"): bind(create_kit),
    ("kit", "show"): bind(get_kit),
    ("kit", "list"): bind(list_kits),
    ("kit", "update"): bind(update_kit),
    ("kit", "status"): bind(set_kit_status),
    ("kit", "item-set"): bind(set_kit_item),
    ("kit", "item-remove"): bind(remove_kit_item),
    ("kit", "availability"): bind(kit_availability),
    ("kit", "pick-list"): bind(kit_pick_list, rename={"kit_quantity": "quantity"}),
    ("kit", "apply-hire"): bind(apply_kit_to_hire, rename={"kit_quantity": "quantity"}),
    ("kit", "apply-quote"): bind(apply_kit_to_quote, rename={"kit_quantity": "quantity"}),
    ("kit", "duplicate"): bind(duplicate_kit),
    ("kit", "price-preview"): bind(
        kit_price_preview, today_dates=("on_date",), rename={"kit_quantity": "quantity"}
    ),
    ("kit", "remove-hire"): bind(remove_kit_from_hire),
    ("report", "kit-usage"): bind(kit_usage),
    ("report", "kit-availability-yards"): bind(kit_availability_by_yard),
    ("report", "kit-returns"): bind(kit_return_completeness),
}

dispatch = make_dispatch(_HANDLERS)
