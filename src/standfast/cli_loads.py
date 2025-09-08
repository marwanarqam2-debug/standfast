"""CLI commands for design load checks (estimating aid)."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.load_calc import TIE_DUTY_CLASSES
from standfast.load_checks import (
    get_load_check,
    list_load_checks,
    load_check_summary,
    record_load_check,
)

_NUMBER = {"required": True, "help": "exact decimal number"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "run and record a load check (estimating aid, not certification)",
        (
            text_arg("--title", required=True),
            ("--checked-on", {"required": True, "help": "ISO date"}),
            ("--total-load-kg", {"help": "exact decimal; omit to derive from --design-id"}),
            int_arg("--leg-count", required=True),
            ("--ground-bearing-kpa", _NUMBER),
            ("--tie-duty-class", {"choices": list(TIE_DUTY_CLASSES), "required": True}),
            int_arg("--tie-count", required=True),
            ("--facade-area-m2", _NUMBER),
            ("--wind-speed-ms", _NUMBER),
            int_arg("--solidity-bp", required=True),
            int_arg("--design-id"),
            int_arg("--proposed-spreader-side-mm"),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list recorded load checks",
        (int_arg("--design-id"), ("--overall-pass", {"action": "store_true", "default": None})),
    ),
    ("show", "show one load check with assumptions", (id_arg("load_check_id"),)),
    ("summary", "pass/fail position over 90 days", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("load-check", "record"): bind(record_load_check, required_dates=("checked_on",)),
    ("load-check", "list"): bind(list_load_checks),
    ("load-check", "show"): bind(get_load_check),
    ("load-check", "summary"): bind(load_check_summary, today_dates=("as_of",)),
    ("report", "load-checks"): bind(load_check_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("load-check", "design load checks (estimating aid)", _COMMANDS),),
    reports=(("load-checks", "load check pass/fail position", (as_of_arg(),)),),
    handlers=_HANDLERS,
)
