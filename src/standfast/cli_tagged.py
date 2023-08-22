"""CLI commands for tagged units and scan events."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
from standfast.tagged_reports import (
    missing_tagged_units,
    scan_history,
    stale_tagged_units,
    tagged_by_yard,
    tagged_labels,
    tagged_summary,
)
from standfast.tagged_units import (
    SCAN_EVENTS,
    TAGGED_STATUSES,
    get_tagged_unit,
    list_tagged_units,
    register_tagged_range,
    register_tagged_unit,
    rename_tagged_unit,
    scan_tagged_unit,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "register",
        "name one pooled unit with a barcode/RFID code",
        (
            ("--code", {"required": True}),
            ("--sku", {"required": True}),
            ("--serial", {}),
            ("--location-id", {"type": int}),
            ("--notes", {}),
        ),
    ),
    (
        "register-range",
        "register a numbered run of tags atomically",
        (
            ("--code-prefix", {"required": True, "help": "e.g. TAG-"}),
            ("--start", {"type": int, "default": 1}),
            ("--count", {"type": int, "required": True}),
            ("--sku", {"required": True}),
            ("--location-id", {"type": int}),
        ),
    ),
    ("show", "show a tagged unit with scan history", (("unit_id", {"type": int}),)),
    (
        "list",
        "list tagged units",
        (
            ("--status", {"choices": list(TAGGED_STATUSES)}),
            ("--sku", {}),
        ),
    ),
    (
        "scan",
        "record a scan: out/in/inspection/damage/lost/found/retire",
        (
            ("unit_id", {"type": int}),
            ("event", {"choices": [event for event in SCAN_EVENTS if event != "register"]}),
            ("--hire-id", {"type": int}),
            ("--location-id", {"type": int}),
            ("--notes", {}),
        ),
    ),
    (
        "notes",
        "replace a unit's notes",
        (("unit_id", {"type": int}), ("--notes", {"required": True})),
    ),
    (
        "history",
        "recent scan events, optionally for one code",
        (("--code", {}), ("--limit", {"type": int, "default": 100})),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "tagged-missing",
        "units scanned out past their hire's expected end",
        (("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),),
    ),
    (
        "tagged-stale",
        "in-yard units not scanned recently",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            ("--stale-days", {"type": int, "default": 90}),
        ),
    ),
    ("tagged-summary", "tag counts and pool reconciliation", ()),
    ("tagged-yards", "in-yard tagged units per yard", ()),
    (
        "tagged-labels",
        "label sheet rows for tagged units",
        (("--status", {"choices": list(TAGGED_STATUSES), "default": "in_yard"}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "tag", "tagged units (serialised high-value items)", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("tag", "register"): lambda db, args, actor: register_tagged_unit(
        db,
        actor=actor(args),
        code=args.code,
        sku=args.sku,
        serial=args.serial,
        yard_location_id=args.location_id,
        notes=args.notes,
    ),
    ("tag", "register-range"): lambda db, args, actor: register_tagged_range(
        db,
        actor=actor(args),
        code_prefix=args.code_prefix,
        start=args.start,
        count=args.count,
        sku=args.sku,
        yard_location_id=args.location_id,
    ),
    ("tag", "show"): lambda db, args, actor: get_tagged_unit(db, args.unit_id),
    ("tag", "list"): lambda db, args, actor: list_tagged_units(
        db, status=args.status, sku=args.sku
    ),
    ("tag", "scan"): lambda db, args, actor: scan_tagged_unit(
        db,
        actor=actor(args),
        unit_id=args.unit_id,
        event=args.event,
        hire_id=args.hire_id,
        yard_location_id=args.location_id,
        notes=args.notes,
    ),
    ("tag", "notes"): lambda db, args, actor: rename_tagged_unit(
        db, actor=actor(args), unit_id=args.unit_id, notes=args.notes
    ),
    ("tag", "history"): lambda db, args, actor: scan_history(db, code=args.code, limit=args.limit),
    ("report", "tagged-missing"): lambda db, args, actor: missing_tagged_units(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "tagged-stale"): lambda db, args, actor: stale_tagged_units(
        db, as_of=date_or_today(args.as_of, "as-of"), stale_days=args.stale_days
    ),
    ("report", "tagged-summary"): lambda db, args, actor: tagged_summary(db),
    ("report", "tagged-yards"): lambda db, args, actor: tagged_by_yard(db),
    ("report", "tagged-labels"): lambda db, args, actor: tagged_labels(db, status=args.status),
}

dispatch = make_dispatch(_HANDLERS)
