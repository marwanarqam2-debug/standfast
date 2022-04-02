"""CLI commands for deliveries, collections and transfers.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation
here first. Returning :data:`NOT_HANDLED` means the command belongs to
the main CLI. All rules live in the domain services -- this module
only parses arguments (including the ``SKU:QTY`` line shorthand and
decimal distance/money at the edge) and passes them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.deliveries import get_delivery, list_deliveries, plan_delivery
from standfast.delivery_load import load_plan
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.store import Database
from standfast.transport_charges import Tariff, parse_distance_km
from standfast.validate import parse_date

NOT_HANDLED = object()


def _parse_lines(values: list[str] | None, *, field: str = "line") -> list[tuple[str, int]] | None:
    """Parse repeatable ``SKU:QTY`` arguments; ``None`` when absent."""
    if not values:
        return None
    lines: list[tuple[str, int]] = []
    for value in values:
        sku, sep, quantity = value.rpartition(":")
        if not sep or not sku.strip() or not quantity.strip():
            raise ValidationError(
                f"{field} must be 'SKU:QTY': {value!r}", code="delivery_line_format_invalid"
            )
        try:
            parsed = int(quantity)
        except ValueError:
            raise ValidationError(
                f"{field} quantity must be a whole number: {value!r}",
                code="delivery_line_format_invalid",
            ) from None
        lines.append((sku.strip(), parsed))
    return lines


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    delivery = sub.add_parser("delivery", help="plan and run deliveries").add_subparsers(
        dest="subcommand", required=True
    )
    plan = delivery.add_parser("plan", help="plan a delivery, collection or transfer")
    plan.add_argument("--kind", required=True, choices=["delivery", "collection", "transfer"])
    plan.add_argument("--hire-id", type=int)
    plan.add_argument("--job-id", type=int, help="diary job to attach to and inherit from")
    plan.add_argument("--vehicle-id", type=int)
    plan.add_argument("--driver-member-id", type=int)
    plan.add_argument("--from-yard-id", type=int)
    plan.add_argument("--to-yard-id", type=int)
    plan.add_argument("--date", help="ISO date YYYY-MM-DD (default: the job's date)")
    plan.add_argument("--window-start", help="24-hour time HH:MM")
    plan.add_argument("--window-end", help="24-hour time HH:MM")
    plan.add_argument("--distance-km", default="0", help="trip distance in kilometres")
    plan.add_argument("--waiting-minutes", type=int, default=0)
    plan.add_argument("--base-charge", default="50.00", help="flat charge per trip")
    plan.add_argument("--per-km-rate", default="1.50", help="charge per kilometre")
    plan.add_argument(
        "--waiting-block-charge",
        default="12.50",
        help="charge per started 15 minutes beyond the included 30",
    )
    plan.add_argument(
        "--line",
        action="append",
        metavar="SKU:QTY",
        help="component line, repeatable; defaults from the hire",
    )
    plan.add_argument("--notes")

    listing = delivery.add_parser("list", help="list deliveries in schedule order")
    listing.add_argument(
        "--status",
        choices=["planned", "loaded", "in_transit", "delivered", "failed", "cancelled"],
    )
    listing.add_argument("--kind", choices=["delivery", "collection", "transfer"])
    listing.add_argument("--hire-id", type=int)
    listing.add_argument("--vehicle-id", type=int)
    listing.add_argument("--driver-member-id", type=int)
    listing.add_argument("--from", dest="date_from", help="ISO date YYYY-MM-DD")
    listing.add_argument("--to", dest="date_to", help="ISO date YYYY-MM-DD")

    show = delivery.add_parser("show", help="show one delivery with its lines")
    show.add_argument("delivery_id", type=int)

    load_plan_cmd = delivery.add_parser("load-plan", help="check the load against vehicle payload")
    load_plan_cmd.add_argument("delivery_id", type=int)
    load_plan_cmd.add_argument("--vehicle-id", type=int, help="assess against this vehicle")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command != "delivery":
        return NOT_HANDLED

    if subcommand == "plan":
        return plan_delivery(
            db,
            actor=actor(args),
            kind=args.kind,
            scheduled_date=parse_date(args.date, field="delivery date") if args.date else None,
            window_start=args.window_start,
            window_end=args.window_end,
            hire_id=args.hire_id,
            job_id=args.job_id,
            vehicle_id=args.vehicle_id,
            driver_member_id=args.driver_member_id,
            from_yard_id=args.from_yard_id,
            to_yard_id=args.to_yard_id,
            distance_metres=parse_distance_km(args.distance_km),
            waiting_minutes=args.waiting_minutes,
            tariff=Tariff(
                base_cents=parse_money(args.base_charge, field="base charge"),
                per_km_cents=parse_money(args.per_km_rate, field="per-kilometre rate"),
                waiting_block_cents=parse_money(
                    args.waiting_block_charge, field="waiting block charge"
                ),
            ),
            lines=_parse_lines(args.line),
            notes=args.notes,
        )
    if subcommand == "list":
        return list_deliveries(
            db,
            status=args.status,
            kind=args.kind,
            hire_id=args.hire_id,
            vehicle_id=args.vehicle_id,
            driver_member_id=args.driver_member_id,
            date_from=parse_date(args.date_from, field="from date") if args.date_from else None,
            date_to=parse_date(args.date_to, field="to date") if args.date_to else None,
        )
    if subcommand == "show":
        return get_delivery(db, args.delivery_id)
    if subcommand == "load-plan":
        return load_plan(db, delivery_id=args.delivery_id, vehicle_id=args.vehicle_id)

    return NOT_HANDLED
