"""CLI commands for the yard gate log."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
)
from standfast.gate import list_movements, on_site, record_entry, record_exit
from standfast.gate_reports import gate_summary, overstay_report

_AT = ("--at", {"help": "ISO YYYY-MM-DDTHH:MM (default: now)"})

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "enter",
        "record a vehicle/visitor entering the yard",
        (
            int_arg("--yard-id", required=True),
            ("--kind", {"choices": ["vehicle", "visitor"], "required": True}),
            ("--subject", {"required": True, "help": "registration or visitor name"}),
            _AT,
            ("--purpose", {"default": "visit"}),
            ("--company", {}),
            int_arg("--vehicle-id"),
            int_arg("--member-id"),
            int_arg("--delivery-id"),
            int_arg("--job-id"),
            int_arg("--site-id"),
            ("--host", {}),
            ("--notes", {}),
        ),
    ),
    ("exit", "record a movement leaving", (id_arg("movement_id"), _AT)),
    ("on-site", "who/what is on site now", (int_arg("--yard-id"),)),
    (
        "list",
        "list gate movements",
        (
            int_arg("--yard-id"),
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
        (_AT, int_arg("--threshold-hours")),
    ),
    (
        "gate-summary",
        "gate movement counts and average dwell",
        (("--from", {"dest": "from_at"}), ("--to", {"dest": "to_at"})),
    ),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("gate", "enter"): bind(
        record_entry,
        now_datetimes=("entered_at",),
        rename={"subject_name": "subject", "entered_at": "at", "host_name": "host"},
    ),
    ("gate", "exit"): bind(record_exit, now_datetimes=("exited_at",), rename={"exited_at": "at"}),
    ("gate", "on-site"): bind(on_site),
    ("gate", "list"): bind(list_movements, datetimes=("from_at", "to_at")),
    ("report", "gate-overstays"): bind(
        overstay_report, now_datetimes=("as_of",), rename={"as_of": "at"}
    ),
    ("report", "gate-summary"): bind(gate_summary, datetimes=("from_at", "to_at")),
}


register, register_reports, dispatch = cli_module(
    groups=(("gate", "yard gate movements", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
