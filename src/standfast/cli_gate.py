"""CLI commands for the yard gate log."""

from __future__ import annotations

import argparse
from datetime import datetime

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
)
from standfast.dates import parse_datetime
from standfast.gate import list_movements, on_site, record_entry, record_exit
from standfast.gate_reports import gate_summary, overstay_report

_AT = ("--at", {"help": "ISO YYYY-MM-DDTHH:MM (default: now)"})

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "enter",
        "record a vehicle/visitor entering the yard",
        (
            ("--yard-id", {"type": int, "required": True}),
            ("--kind", {"choices": ["vehicle", "visitor"], "required": True}),
            ("--subject", {"required": True, "help": "registration or visitor name"}),
            _AT,
            ("--purpose", {"default": "visit"}),
            ("--company", {}),
            ("--vehicle-id", {"type": int}),
            ("--member-id", {"type": int}),
            ("--delivery-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--host", {}),
            ("--notes", {}),
        ),
    ),
    ("exit", "record a movement leaving", (("movement_id", {"type": int}), _AT)),
    ("on-site", "who/what is on site now", (("--yard-id", {"type": int}),)),
    (
        "list",
        "list gate movements",
        (
            ("--yard-id", {"type": int}),
            ("--kind", {}),
            ("--from", {"dest": "from_at"}),
            ("--to", {"dest": "to_at"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "gate-overstays",
        "movements on site beyond the overstay threshold",
        (_AT, ("--threshold-hours", {"type": int})),
    ),
    (
        "gate-summary",
        "gate movement counts and average dwell",
        (("--from", {"dest": "from_at"}), ("--to", {"dest": "to_at"})),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "gate", "yard gate movements", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _at(value: str | None) -> datetime:
    if value:
        return parse_datetime(value, field="at")
    return datetime.now().replace(second=0, microsecond=0)


def _optional_at(value: str | None, field: str) -> datetime | None:
    return parse_datetime(value, field=field) if value else None


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("gate", "enter"): lambda db, args, actor: record_entry(
        db,
        actor=actor(args),
        yard_id=args.yard_id,
        kind=args.kind,
        subject_name=args.subject,
        entered_at=_at(args.at),
        purpose=args.purpose,
        company=args.company,
        vehicle_id=args.vehicle_id,
        member_id=args.member_id,
        delivery_id=args.delivery_id,
        job_id=args.job_id,
        site_id=args.site_id,
        host_name=args.host,
        notes=args.notes,
    ),
    ("gate", "exit"): lambda db, args, actor: record_exit(
        db, actor=actor(args), movement_id=args.movement_id, exited_at=_at(args.at)
    ),
    ("gate", "on-site"): lambda db, args, actor: on_site(db, yard_id=args.yard_id),
    ("gate", "list"): lambda db, args, actor: list_movements(
        db,
        yard_id=args.yard_id,
        kind=args.kind,
        from_at=_optional_at(args.from_at, "from"),
        to_at=_optional_at(args.to_at, "to"),
    ),
    ("report", "gate-overstays"): lambda db, args, actor: overstay_report(
        db, as_of=_at(args.at), threshold_hours=args.threshold_hours
    ),
    ("report", "gate-summary"): lambda db, args, actor: gate_summary(
        db,
        from_at=_optional_at(args.from_at, "from"),
        to_at=_optional_at(args.to_at, "to"),
    ),
}

dispatch = make_dispatch(_HANDLERS)
