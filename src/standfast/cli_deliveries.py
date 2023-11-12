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
from typing import Any

from standfast.cli_args import CommandSpec, Handler, add_group, make_dispatch, optional_date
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


_DELIVERY_ID: tuple[str, dict[str, Any]] = ("delivery_id", {"type": int})
_VEHICLE: tuple[str, dict[str, Any]] = ("--vehicle-id", {"type": int})
_DRIVER: tuple[str, dict[str, Any]] = ("--driver-member-id", {"type": int})
_KINDS = ["delivery", "collection", "transfer"]


def _lines_arg(name: str, help_text: str) -> tuple[str, dict[str, Any]]:
    return (name, {"action": "append", "metavar": "SKU:QTY", "help": help_text})


_DELIVERY_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "plan",
        "plan a delivery, collection or transfer",
        (
            ("--kind", {"required": True, "choices": _KINDS}),
            ("--hire-id", {"type": int}),
            ("--job-id", {"type": int, "help": "diary job to attach to and inherit from"}),
            _VEHICLE,
            _DRIVER,
            ("--from-yard-id", {"type": int}),
            ("--to-yard-id", {"type": int}),
            ("--date", {"help": "ISO date YYYY-MM-DD (default: the job's date)"}),
            ("--window-start", {"help": "24-hour time HH:MM"}),
            ("--window-end", {"help": "24-hour time HH:MM"}),
            ("--distance-km", {"default": "0", "help": "trip distance in kilometres"}),
            ("--waiting-minutes", {"type": int, "default": 0}),
            ("--base-charge", {"help": "flat charge (default: settings tariff)"}),
            ("--per-km-rate", {"help": "per-km charge (default: settings tariff)"}),
            (
                "--waiting-block-charge",
                {"help": "per started 15 min beyond 30 included (default: settings tariff)"},
            ),
            _lines_arg("--line", "component line, repeatable; defaults from the hire"),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list deliveries in schedule order",
        (
            (
                "--status",
                {
                    "choices": [
                        "planned",
                        "loaded",
                        "in_transit",
                        "delivered",
                        "failed",
                        "cancelled",
                    ]
                },
            ),
            ("--kind", {"choices": _KINDS}),
            ("--hire-id", {"type": int}),
            _VEHICLE,
            _DRIVER,
            ("--from", {"dest": "date_from", "help": "ISO date YYYY-MM-DD"}),
            ("--to", {"dest": "date_to", "help": "ISO date YYYY-MM-DD"}),
        ),
    ),
    ("show", "show one delivery with its lines", (_DELIVERY_ID,)),
    (
        "load-plan",
        "check the load against vehicle payload",
        (_DELIVERY_ID, ("--vehicle-id", {"type": int, "help": "assess against this vehicle"})),
    ),
    (
        "load",
        "load a planned delivery onto its vehicle",
        (
            _DELIVERY_ID,
            _VEHICLE,
            _DRIVER,
            _lines_arg("--loaded-line", "loaded quantity, repeatable; defaults to the full plan"),
        ),
    ),
    ("unload", "take a loaded delivery back to planned", (_DELIVERY_ID,)),
    ("dispatch", "send a loaded delivery out", (_DELIVERY_ID, _DRIVER)),
    (
        "complete",
        "record proof of delivery",
        (
            _DELIVERY_ID,
            ("--received-by", {"required": True}),
            _lines_arg(
                "--delivered-line",
                "delivered quantity, repeatable; defaults to what was loaded",
            ),
            (
                "--condition",
                {
                    "action": "append",
                    "metavar": "SKU:NOTE",
                    "help": "condition note for a line, repeatable",
                },
            ),
            ("--waiting-minutes", {"type": int}),
            ("--delivered-at", {"help": "ISO timestamp (default: now)"}),
            (
                "--record-returns",
                {
                    "action": "store_true",
                    "help": "collections only: record the hire return in the same step",
                },
            ),
            _lines_arg("--damaged-line", "of the delivered quantity, how much came back damaged"),
        ),
    ),
    (
        "fail",
        "mark a live delivery failed",
        (_DELIVERY_ID, ("--reason", {"required": True}), ("--waiting-minutes", {"type": int})),
    ),
    (
        "cancel",
        "cancel a planned delivery",
        (_DELIVERY_ID, ("--reason", {"required": True})),
    ),
    (
        "reschedule",
        "move a planned delivery",
        (
            _DELIVERY_ID,
            ("--date", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--window-start", {"required": True, "help": "24-hour time HH:MM"}),
            ("--window-end", {"required": True, "help": "24-hour time HH:MM"}),
            _VEHICLE,
            _DRIVER,
        ),
    ),
    ("note", "print the delivery note", (_DELIVERY_ID,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "delivery", "plan and run deliveries", _DELIVERY_COMMANDS)


def _note(db: Any, args: Any, actor: Any) -> Any:
    del actor
    note = delivery_note(db, args.delivery_id)
    return note if args.json else render_text(delivery_note_document(db, args.delivery_id))


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("delivery", "plan"): lambda db, args, actor: plan_delivery(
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
    ),
    ("delivery", "list"): lambda db, args, actor: list_deliveries(
        db,
        status=args.status,
        kind=args.kind,
        hire_id=args.hire_id,
        vehicle_id=args.vehicle_id,
        driver_member_id=args.driver_member_id,
        date_from=optional_date(args.date_from, "from date"),
        date_to=optional_date(args.date_to, "to date"),
    ),
    ("delivery", "show"): lambda db, args, actor: get_delivery(db, args.delivery_id),
    ("delivery", "load-plan"): lambda db, args, actor: load_plan(
        db, delivery_id=args.delivery_id, vehicle_id=args.vehicle_id
    ),
    ("delivery", "load"): lambda db, args, actor: load_delivery(
        db,
        actor=actor(args),
        delivery_id=args.delivery_id,
        loaded_lines=_parse_lines(args.loaded_line, field="loaded line"),
        vehicle_id=args.vehicle_id,
        driver_member_id=args.driver_member_id,
    ),
    ("delivery", "unload"): lambda db, args, actor: unload_delivery(
        db, actor=actor(args), delivery_id=args.delivery_id
    ),
    ("delivery", "dispatch"): lambda db, args, actor: dispatch_delivery(
        db,
        actor=actor(args),
        delivery_id=args.delivery_id,
        driver_member_id=args.driver_member_id,
    ),
    ("delivery", "complete"): lambda db, args, actor: complete_delivery(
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
    ),
    ("delivery", "fail"): lambda db, args, actor: fail_delivery(
        db,
        actor=actor(args),
        delivery_id=args.delivery_id,
        reason=args.reason,
        waiting_minutes=args.waiting_minutes,
    ),
    ("delivery", "cancel"): lambda db, args, actor: cancel_delivery(
        db, actor=actor(args), delivery_id=args.delivery_id, reason=args.reason
    ),
    ("delivery", "reschedule"): lambda db, args, actor: reschedule_delivery(
        db,
        actor=actor(args),
        delivery_id=args.delivery_id,
        scheduled_date=parse_date(args.date, field="delivery date"),
        window_start=args.window_start,
        window_end=args.window_end,
        vehicle_id=args.vehicle_id,
        driver_member_id=args.driver_member_id,
    ),
    ("delivery", "note"): _note,
}

dispatch = make_dispatch(_HANDLERS)
