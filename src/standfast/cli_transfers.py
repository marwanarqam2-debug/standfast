"""CLI commands for yard-to-yard transfer orders."""

from __future__ import annotations

import argparse
from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
from standfast.errors import ValidationError
from standfast.transfer_reports import (
    create_fulfilment_transfers,
    hire_fulfilment_plan,
    transfer_ageing,
    yard_stock_summary,
)
from standfast.transfers import (
    cancel_transfer,
    create_transfer,
    declare_transfer_variance,
    dispatch_transfer,
    get_transfer,
    list_transfers,
    receive_transfer,
)


def _parse_line(value: str) -> tuple[str, int, int, str]:
    """``SKU:LOCATION_ID:QUANTITY[:POOL]`` transfer line shorthand."""
    parts = value.split(":")
    if len(parts) not in (3, 4) or not parts[0].strip():
        raise ValidationError(
            f"transfer line must be 'SKU:LOCATION_ID:QUANTITY[:POOL]': {value!r}",
            code="transfer_line_format_invalid",
        )
    try:
        location_id = int(parts[1])
        quantity = int(parts[2])
    except ValueError:
        raise ValidationError(
            f"transfer line location and quantity must be integers: {value!r}",
            code="transfer_line_format_invalid",
        ) from None
    pool = parts[3].strip() if len(parts) == 4 else "serviceable"
    return parts[0].strip(), location_id, quantity, pool


_ORDER_ID: tuple[str, dict[str, Any]] = ("order_id", {"type": int})
_FROM_YARD: tuple[str, dict[str, Any]] = ("--from-yard-id", {"type": int})
_TO_YARD: tuple[str, dict[str, Any]] = ("--to-yard-id", {"type": int})
_LINE_ID: tuple[str, dict[str, Any]] = ("--line-id", {"type": int, "required": True})
_QUANTITY: tuple[str, dict[str, Any]] = ("--quantity", {"type": int, "required": True})
_REASON: tuple[str, dict[str, Any]] = ("--reason", {"required": True})

_TRANSFER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "plan a transfer (reserves nothing)",
        (
            ("--from-yard-id", {"type": int, "required": True}),
            ("--to-yard-id", {"type": int, "required": True}),
            (
                "--line",
                {
                    "action": "append",
                    "required": True,
                    "metavar": "SKU:LOCATION_ID:QUANTITY[:POOL]",
                    "help": "source shelf line, repeatable; pool serviceable or damaged",
                },
            ),
            ("--notes", {}),
        ),
    ),
    ("dispatch", "pick lines into the in-transit pool", (_ORDER_ID,)),
    ("show", "show one transfer order with lines", (_ORDER_ID,)),
    (
        "receive",
        "shelve received units",
        (_ORDER_ID, _LINE_ID, ("--location-id", {"type": int, "required": True}), _QUANTITY),
    ),
    (
        "variance",
        "write off units that never arrive",
        (_ORDER_ID, _LINE_ID, _QUANTITY, _REASON),
    ),
    ("cancel", "cancel a draft order", (_ORDER_ID, _REASON)),
    (
        "list",
        "list transfer orders",
        (
            (
                "--status",
                {
                    "choices": [
                        "draft",
                        "dispatched",
                        "part_received",
                        "received",
                        "cancelled",
                    ]
                },
            ),
            _FROM_YARD,
            _TO_YARD,
        ),
    ),
    (
        "fulfil",
        "draft transfers fulfilling a hire into one yard",
        (("hire_id", {"type": int}), ("--to-yard-id", {"type": int, "required": True})),
    ),
)

_REPORT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "transfer-ageing",
        "stock still in transit, by age",
        (("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),),
    ),
    ("yard-summary", "shelved units/value and transit per yard", ()),
    (
        "fulfilment",
        "how a hire would be fulfilled across yards",
        (("hire_id", {"type": int}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "transfer", "yard-to-yard transfer orders", _TRANSFER_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORT_COMMANDS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("transfer", "create"): lambda db, args, actor: create_transfer(
        db,
        actor=actor(args),
        from_yard_id=args.from_yard_id,
        to_yard_id=args.to_yard_id,
        lines=[_parse_line(value) for value in args.line],
        notes=args.notes,
    ),
    ("transfer", "dispatch"): lambda db, args, actor: dispatch_transfer(
        db, actor=actor(args), order_id=args.order_id
    ),
    ("transfer", "show"): lambda db, args, actor: get_transfer(db, args.order_id),
    ("transfer", "receive"): lambda db, args, actor: receive_transfer(
        db,
        actor=actor(args),
        order_id=args.order_id,
        line_id=args.line_id,
        location_id=args.location_id,
        quantity=args.quantity,
    ),
    ("transfer", "variance"): lambda db, args, actor: declare_transfer_variance(
        db,
        actor=actor(args),
        order_id=args.order_id,
        line_id=args.line_id,
        quantity=args.quantity,
        reason=args.reason,
    ),
    ("transfer", "cancel"): lambda db, args, actor: cancel_transfer(
        db, actor=actor(args), order_id=args.order_id, reason=args.reason
    ),
    ("transfer", "fulfil"): lambda db, args, actor: create_fulfilment_transfers(
        db, actor=actor(args), hire_id=args.hire_id, to_yard_id=args.to_yard_id
    ),
    ("transfer", "list"): lambda db, args, actor: list_transfers(
        db, status=args.status, from_yard_id=args.from_yard_id, to_yard_id=args.to_yard_id
    ),
    ("report", "transfer-ageing"): lambda db, args, actor: transfer_ageing(
        db, as_of=date_or_today(args.as_of, "as-of date")
    ),
    ("report", "yard-summary"): lambda db, args, actor: yard_stock_summary(db),
    ("report", "fulfilment"): lambda db, args, actor: hire_fulfilment_plan(
        db, hire_id=args.hire_id
    ),
}

dispatch = make_dispatch(_HANDLERS)
