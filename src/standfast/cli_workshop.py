"""CLI commands for workshop repair orders and their reports.

All rules live in the domain services; this module only parses
arguments -- decimal money and ISO dates at the edge -- and passes
them through.
"""

from __future__ import annotations

import argparse

from standfast.analytics.workshop import (
    repair_queue,
    repair_vs_replacement,
    turnaround_report,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
from standfast.money import parse_money
from standfast.workshop import (
    await_parts,
    cancel_repair_order,
    get_repair_order,
    list_repair_orders,
    raise_repair_order,
    reprioritise_repair_order,
    resume_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order, scrap_repair_order
from standfast.workshop_costing import add_repair_part, log_labour, remove_repair_part

_REPAIR_ORDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "raise",
        "raise a repair order from the damaged pool",
        (
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
            ("--fault", {"required": True, "help": "what is wrong with the units"}),
            ("--source", {"default": "stock", "choices": ["hire", "inspection", "stock"]}),
            ("--hire-id", {"type": int}),
            ("--inspection-id", {"type": int}),
            ("--priority", {"default": "normal", "choices": ["low", "normal", "high", "urgent"]}),
            ("--labour-rate", {"default": "0", "help": "decimal amount per labour hour"}),
            ("--from-location-id", {"type": int, "help": "quarantine location the units sit in"}),
            ("--date", {"help": "raised date, ISO YYYY-MM-DD (default: today)"}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list repair orders",
        (
            (
                "--status",
                {
                    "choices": [
                        "queued",
                        "in_progress",
                        "awaiting_parts",
                        "completed",
                        "scrapped",
                        "cancelled",
                    ]
                },
            ),
            ("--sku", {}),
        ),
    ),
    ("show", "show one repair order with its parts", (("repair_order_id", {"type": int}),)),
    (
        "start",
        "start work on a queued order",
        (("repair_order_id", {"type": int}), ("--date", {"help": "started date (default: today)"})),
    ),
    ("await-parts", "park an order while parts are sourced", (("repair_order_id", {"type": int}),)),
    ("resume", "resume an order awaiting parts", (("repair_order_id", {"type": int}),)),
    (
        "reprioritise",
        "change an open order's priority",
        (
            ("repair_order_id", {"type": int}),
            ("priority", {"choices": ["low", "normal", "high", "urgent"]}),
        ),
    ),
    (
        "cancel",
        "cancel an open order",
        (("repair_order_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "add-part",
        "consume serviceable stock as a part",
        (
            ("repair_order_id", {"type": int}),
            ("--sku", {"required": True}),
            ("--quantity", {"type": int, "required": True}),
            ("--unit-cost", {"help": "decimal; default is replacement cost"}),
        ),
    ),
    (
        "remove-part",
        "return an unused part to stock",
        (("repair_order_id", {"type": int}), ("--sku", {"required": True})),
    ),
    (
        "labour",
        "log labour minutes on an order",
        (
            ("repair_order_id", {"type": int}),
            ("--minutes", {"type": int, "required": True}),
            ("--labour-rate", {"help": "decimal per hour; reprices all minutes"}),
        ),
    ),
    (
        "complete",
        "complete an order as repaired",
        (
            ("repair_order_id", {"type": int}),
            ("--date", {"help": "completed date (default: today)"}),
            ("--labour-minutes", {"type": int, "default": 0}),
            ("--to-location-id", {"type": int, "help": "shelve repaired units serviceable here"}),
        ),
    ),
    (
        "scrap",
        "scrap the units and write them off",
        (
            ("repair_order_id", {"type": int}),
            ("--reason", {"required": True}),
            ("--date", {"help": "scrapped date (default: today)"}),
            ("--labour-minutes", {"type": int, "default": 0}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "repair-queue",
        "open repair orders by priority and age",
        (("--as-of", {"help": "ISO date (default: today)"}),),
    ),
    (
        "repair-turnaround",
        "raised-to-completed days for finished repairs",
        (
            ("--from", {"dest": "date_from", "help": "completed on/after this date"}),
            ("--to", {"dest": "date_to", "help": "completed on/before this date"}),
        ),
    ),
    (
        "repair-vs-replacement",
        "repair cost against replacement cost",
        (
            ("--only-exceeds", {"action": "store_true", "help": "only orders at/over replacement"}),
            ("--finished-only", {"action": "store_true", "help": "exclude open orders"}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "repair-order", "workshop repair orders", _REPAIR_ORDER_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("repair-order", "raise"): lambda db, args, actor: raise_repair_order(
        db,
        actor=actor(args),
        sku=args.sku,
        quantity=args.quantity,
        fault_description=args.fault,
        source=args.source,
        source_hire_id=args.hire_id,
        source_inspection_id=args.inspection_id,
        priority=args.priority,
        labour_rate_cents_per_hour=parse_money(args.labour_rate, field="labour rate"),
        from_location_id=args.from_location_id,
        raised_on=optional_date(args.date, "raised date"),
        notes=args.notes,
    ),
    ("repair-order", "list"): lambda db, args, actor: list_repair_orders(
        db, status=args.status, sku=args.sku
    ),
    ("repair-order", "show"): lambda db, args, actor: get_repair_order(db, args.repair_order_id),
    ("repair-order", "start"): lambda db, args, actor: start_repair_order(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        started_on=optional_date(args.date, "started date"),
    ),
    ("repair-order", "await-parts"): lambda db, args, actor: await_parts(
        db, actor=actor(args), repair_order_id=args.repair_order_id
    ),
    ("repair-order", "resume"): lambda db, args, actor: resume_repair_order(
        db, actor=actor(args), repair_order_id=args.repair_order_id
    ),
    ("repair-order", "reprioritise"): lambda db, args, actor: reprioritise_repair_order(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        priority=args.priority,
    ),
    ("repair-order", "cancel"): lambda db, args, actor: cancel_repair_order(
        db, actor=actor(args), repair_order_id=args.repair_order_id, reason=args.reason
    ),
    ("repair-order", "add-part"): lambda db, args, actor: add_repair_part(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        sku=args.sku,
        quantity=args.quantity,
        unit_cost_cents=(
            parse_money(args.unit_cost, field="unit cost") if args.unit_cost is not None else None
        ),
    ),
    ("repair-order", "remove-part"): lambda db, args, actor: remove_repair_part(
        db, actor=actor(args), repair_order_id=args.repair_order_id, sku=args.sku
    ),
    ("repair-order", "labour"): lambda db, args, actor: log_labour(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        minutes=args.minutes,
        rate_cents_per_hour=(
            parse_money(args.labour_rate, field="labour rate")
            if args.labour_rate is not None
            else None
        ),
    ),
    ("repair-order", "complete"): lambda db, args, actor: complete_repair_order(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        completed_on=optional_date(args.date, "completed date"),
        labour_minutes=args.labour_minutes,
        to_location_id=args.to_location_id,
    ),
    ("repair-order", "scrap"): lambda db, args, actor: scrap_repair_order(
        db,
        actor=actor(args),
        repair_order_id=args.repair_order_id,
        reason=args.reason,
        completed_on=optional_date(args.date, "scrapped date"),
        labour_minutes=args.labour_minutes,
    ),
    ("report", "repair-queue"): lambda db, args, actor: repair_queue(
        db,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("report", "repair-turnaround"): lambda db, args, actor: turnaround_report(
        db,
        date_from=(optional_date(args.date_from, "from date")),
        date_to=optional_date(args.date_to, "to date"),
    ),
    ("report", "repair-vs-replacement"): lambda db, args, actor: repair_vs_replacement(
        db,
        only_exceeds=args.only_exceeds,
        include_open=not args.finished_only,
    ),
}


dispatch = make_dispatch(_HANDLERS)
