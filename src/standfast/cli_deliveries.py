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

from standfast.cli_args import optional_date
from standfast.deliveries import get_delivery, list_deliveries, plan_delivery
from standfast.delivery_amendments import cancel_delivery, fail_delivery, reschedule_delivery
from standfast.delivery_lifecycle import (
    complete_delivery,
    dispatch_delivery,
    load_delivery,
    unload_delivery,
)
from standfast.delivery_load import load_plan
from standfast.delivery_note import delivery_note
from standfast.documents.core import render_text
from standfast.documents.operations import delivery_note_document
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.settings import default_transport_tariff
from standfast.store import Database
from standfast.transport_charges import Tariff, parse_distance_km
from standfast.validate import parse_date

NOT_HANDLED = object()


def _tariff(db: Database, args: argparse.Namespace) -> Tariff:
    """Explicit charges win per-field; the rest come from settings."""
    default = default_transport_tariff(db)
    return Tariff(
        base_cents=parse_money(args.base_charge, field="base charge")
        if args.base_charge is not None
        else default.base_cents,
        per_km_cents=parse_money(args.per_km_rate, field="per-kilometre rate")
        if args.per_km_rate is not None
        else default.per_km_cents,
        waiting_block_cents=parse_money(args.waiting_block_charge, field="waiting block charge")
        if args.waiting_block_charge is not None
        else default.waiting_block_cents,
    )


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


def _parse_condition_notes(values: list[str] | None) -> list[tuple[str, str]]:
    """Parse repeatable ``SKU:note`` arguments; the note may contain colons."""
    notes: list[tuple[str, str]] = []
    for value in values or []:
        sku, sep, note = value.partition(":")
        if not sep or not sku.strip() or not note.strip():
            raise ValidationError(
                f"condition must be 'SKU:note': {value!r}",
                code="delivery_condition_format_invalid",
            )
        notes.append((sku.strip(), note.strip()))
    return notes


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
    plan.add_argument("--base-charge", help="flat charge (default: settings tariff)")
    plan.add_argument("--per-km-rate", help="per-km charge (default: settings tariff)")
    plan.add_argument(
        "--waiting-block-charge",
        help="per started 15 min beyond 30 included (default: settings tariff)",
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

    load = delivery.add_parser("load", help="load a planned delivery onto its vehicle")
    load.add_argument("delivery_id", type=int)
    load.add_argument("--vehicle-id", type=int)
    load.add_argument("--driver-member-id", type=int)
    load.add_argument(
        "--loaded-line",
        action="append",
        metavar="SKU:QTY",
        help="loaded quantity, repeatable; defaults to the full plan",
    )
    unload = delivery.add_parser("unload", help="take a loaded delivery back to planned")
    unload.add_argument("delivery_id", type=int)
    dispatch_cmd = delivery.add_parser("dispatch", help="send a loaded delivery out")
    dispatch_cmd.add_argument("delivery_id", type=int)
    dispatch_cmd.add_argument("--driver-member-id", type=int)
    complete = delivery.add_parser("complete", help="record proof of delivery")
    complete.add_argument("delivery_id", type=int)
    complete.add_argument("--received-by", required=True)
    complete.add_argument(
        "--delivered-line",
        action="append",
        metavar="SKU:QTY",
        help="delivered quantity, repeatable; defaults to what was loaded",
    )
    complete.add_argument(
        "--condition",
        action="append",
        metavar="SKU:NOTE",
        help="condition note for a line, repeatable",
    )
    complete.add_argument("--waiting-minutes", type=int)
    complete.add_argument("--delivered-at", help="ISO timestamp (default: now)")
    complete.add_argument(
        "--record-returns",
        action="store_true",
        help="collections only: record the hire return in the same step",
    )
    complete.add_argument(
        "--damaged-line",
        action="append",
        metavar="SKU:QTY",
        help="of the delivered quantity, how much came back damaged",
    )
    fail = delivery.add_parser("fail", help="mark a live delivery failed")
    fail.add_argument("delivery_id", type=int)
    fail.add_argument("--reason", required=True)
    fail.add_argument("--waiting-minutes", type=int)
    cancel = delivery.add_parser("cancel", help="cancel a planned delivery")
    cancel.add_argument("delivery_id", type=int)
    cancel.add_argument("--reason", required=True)
    reschedule = delivery.add_parser("reschedule", help="move a planned delivery")
    reschedule.add_argument("delivery_id", type=int)
    reschedule.add_argument("--date", required=True, help="ISO date YYYY-MM-DD")
    reschedule.add_argument("--window-start", required=True, help="24-hour time HH:MM")
    reschedule.add_argument("--window-end", required=True, help="24-hour time HH:MM")
    reschedule.add_argument("--vehicle-id", type=int)
    reschedule.add_argument("--driver-member-id", type=int)
    note = delivery.add_parser("note", help="print the delivery note")
    note.add_argument("delivery_id", type=int)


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
            scheduled_date=optional_date(args.date, "delivery date"),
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
            tariff=_tariff(db, args),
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
            date_from=optional_date(args.date_from, "from date"),
            date_to=optional_date(args.date_to, "to date"),
        )
    if subcommand == "show":
        return get_delivery(db, args.delivery_id)
    if subcommand == "load-plan":
        return load_plan(db, delivery_id=args.delivery_id, vehicle_id=args.vehicle_id)
    if subcommand == "load":
        return load_delivery(
            db,
            actor=actor(args),
            delivery_id=args.delivery_id,
            loaded_lines=_parse_lines(args.loaded_line, field="loaded line"),
            vehicle_id=args.vehicle_id,
            driver_member_id=args.driver_member_id,
        )
    if subcommand == "unload":
        return unload_delivery(db, actor=actor(args), delivery_id=args.delivery_id)
    if subcommand == "dispatch":
        return dispatch_delivery(
            db,
            actor=actor(args),
            delivery_id=args.delivery_id,
            driver_member_id=args.driver_member_id,
        )
    if subcommand == "complete":
        return complete_delivery(
            db,
            actor=actor(args),
            delivery_id=args.delivery_id,
            received_by=args.received_by,
            delivered_lines=_parse_lines(args.delivered_line, field="delivered line"),
            condition_notes=_parse_condition_notes(args.condition),
            waiting_minutes=args.waiting_minutes,
            delivered_at=args.delivered_at,
            record_returns=args.record_returns,
            damaged_lines=_parse_lines(args.damaged_line, field="damaged line") or (),
        )
    if subcommand == "fail":
        return fail_delivery(
            db,
            actor=actor(args),
            delivery_id=args.delivery_id,
            reason=args.reason,
            waiting_minutes=args.waiting_minutes,
        )
    if subcommand == "cancel":
        return cancel_delivery(
            db, actor=actor(args), delivery_id=args.delivery_id, reason=args.reason
        )
    if subcommand == "reschedule":
        return reschedule_delivery(
            db,
            actor=actor(args),
            delivery_id=args.delivery_id,
            scheduled_date=parse_date(args.date, field="delivery date"),
            window_start=args.window_start,
            window_end=args.window_end,
            vehicle_id=args.vehicle_id,
            driver_member_id=args.driver_member_id,
        )
    if subcommand == "note":
        note = delivery_note(db, args.delivery_id)
        return note if args.json else render_text(delivery_note_document(db, args.delivery_id))

    return NOT_HANDLED
