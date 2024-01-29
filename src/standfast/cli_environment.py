"""CLI commands for waste/environment and their reports."""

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
    optional_date,
    reason_arg,
    text_arg,
)
from standfast.environment_reports import carbon_report, waste_monthly, waste_summary
from standfast.money import parse_money
from standfast.waste import (
    create_stream,
    get_consignment,
    list_consignments,
    list_streams,
    parse_weight_kg,
    record_consignment,
    set_stream_status,
    void_consignment,
)

_RANGE = (
    ("--from", {"dest": "from_date", "help": "ISO YYYY-MM-DD"}),
    ("--to", {"dest": "to_date", "help": "ISO YYYY-MM-DD"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "stream-add",
        "add a waste stream",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            text_arg("--category", required=True),
            ("--hazardous", {"action": "store_true"}),
            ("--recyclable", {"action": "store_true"}),
            ("--notes", {}),
        ),
    ),
    ("streams", "list waste streams", (("--status", {}),)),
    (
        "stream-status",
        "activate or retire a waste stream",
        (("code", {}), ("status", {"choices": ["active", "retired"]})),
    ),
    (
        "consign",
        "record a waste consignment leaving the yard",
        (
            text_arg("--stream", required=True),
            text_arg("--carrier", required=True),
            text_arg("--destination", required=True),
            text_arg("--destination-type", required=True),
            ("--weight-kg", {"required": True, "help": "kilograms, up to 3 decimals"}),
            ("--on", {"help": "ISO YYYY-MM-DD (default: today)"}),
            int_arg("--yard-id"),
            int_arg("--incident-id"),
            ("--carrier-licence", {}),
            ("--transfer-note", {}),
            ("--cost", {"default": "0"}),
            ("--notes", {}),
        ),
    ),
    (
        "consignments",
        "list waste consignments",
        (("--stream", {}), ("--status", {}), *_RANGE),
    ),
    ("consignment", "show one consignment", (id_arg("consignment_id"),)),
    (
        "void",
        "void a consignment with a reason",
        (
            id_arg("consignment_id"),
            reason_arg(),
            ("--on", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("waste-summary", "waste totals and diversion rate", _RANGE),
    ("waste-monthly", "waste by month", _RANGE),
    ("carbon", "estimated CO2e from logged fuel (labelled estimate)", _RANGE),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "environment", "waste streams, consignments, carbon", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("environment", "stream-add"): lambda db, args, actor: create_stream(
        db,
        actor=actor(args),
        code=args.code,
        name=args.name,
        category=args.category,
        hazardous=args.hazardous,
        recyclable=args.recyclable,
        notes=args.notes,
    ),
    ("environment", "streams"): lambda db, args, actor: list_streams(db, status=args.status),
    ("environment", "stream-status"): lambda db, args, actor: set_stream_status(
        db, actor=actor(args), code=args.code, status=args.status
    ),
    ("environment", "consign"): lambda db, args, actor: record_consignment(
        db,
        actor=actor(args),
        stream_code=args.stream,
        carrier_name=args.carrier,
        destination=args.destination,
        destination_type=args.destination_type,
        weight_grams=parse_weight_kg(args.weight_kg),
        consigned_on=date_or_today(args.on, "on"),
        yard_id=args.yard_id,
        incident_id=args.incident_id,
        carrier_licence=args.carrier_licence,
        transfer_note_ref=args.transfer_note,
        cost_cents=parse_money(args.cost, field="consignment cost"),
        notes=args.notes,
    ),
    ("environment", "consignments"): lambda db, args, actor: list_consignments(
        db,
        stream_code=args.stream,
        status=args.status,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
    ),
    ("environment", "consignment"): lambda db, args, actor: get_consignment(
        db, args.consignment_id
    ),
    ("environment", "void"): lambda db, args, actor: void_consignment(
        db,
        actor=actor(args),
        consignment_id=args.consignment_id,
        voided_on=date_or_today(args.on, "on"),
        reason=args.reason,
    ),
    ("report", "waste-summary"): lambda db, args, actor: waste_summary(
        db,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
    ),
    ("report", "waste-monthly"): lambda db, args, actor: waste_monthly(
        db,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
    ),
    ("report", "carbon"): lambda db, args, actor: carbon_report(
        db,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
    ),
}

dispatch = make_dispatch(_HANDLERS)
