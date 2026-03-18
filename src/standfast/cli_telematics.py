"""CLI commands for vehicle telematics pings (manual import only)."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    int_arg,
    text_arg,
)
from standfast.telematics import list_pings, record_ping
from standfast.telematics_import import import_pings_file
from standfast.telematics_reports import idle_report, journeys, telematics_summary

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "ping-add",
        "record one vehicle ping with plausibility checks",
        (
            int_arg("--vehicle-id", required=True),
            ("--recorded-at", {"required": True, "help": "ISO datetime YYYY-MM-DDTHH:MM"}),
            int_arg("--odometer-km", required=True),
            text_arg("--latitude", required=True),
            text_arg("--longitude", required=True),
            text_arg("--speed-kmh"),
            ("--ignition", {"choices": ["on", "off"]}),
            ("--notes", {}),
        ),
    ),
    (
        "import",
        "import a telematics CSV export (per-row report)",
        (("file", {"help": "CSV file to import"}), ("--dry-run", {"action": "store_true"})),
    ),
    (
        "list",
        "list vehicle pings",
        (
            int_arg("--vehicle-id"),
            ("--recorded-from", {"help": "ISO datetime"}),
            ("--recorded-to", {"help": "ISO datetime"}),
        ),
    ),
    ("journeys", "reconstructed journeys from pings", (int_arg("--vehicle-id"),)),
    ("idle", "idling minutes per vehicle", (int_arg("--vehicle-id"),)),
    (
        "summary",
        "ping coverage and staleness per vehicle",
        (as_of_arg(), int_arg("--stale-days", default=7)),
    ),
)


def _ignition(value: str | None) -> bool | None:
    return None if value is None else value == "on"


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("telematics", "ping-add"): bind(
        record_ping,
        datetimes=("recorded_at",),
        transforms={"ignition": _ignition},
    ),
    ("telematics", "import"): bind(import_pings_file, rename={"path": "file"}),
    ("telematics", "list"): bind(list_pings, datetimes=("recorded_from", "recorded_to")),
    ("telematics", "journeys"): bind(journeys),
    ("telematics", "idle"): bind(idle_report),
    ("telematics", "summary"): bind(telematics_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("telematics", "vehicle telematics pings (manual import)", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
