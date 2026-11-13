"""CLI commands for the scheduling planner and day/week boards."""

from __future__ import annotations

from standfast.board import day_board, week_board
from standfast.cli_args import REQUIRED_DATE_KWARGS, CommandSpec, Handler, bind, cli_module, int_arg
from standfast.planner import find_slot, suggest_crews

_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]

_PLANNER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "slot",
        "earliest workable window, or why none",
        (
            ("--kind", {"required": True, "choices": _KINDS}),
            int_arg("--duration-minutes", required=True),
            ("--from", {"dest": "window_from", **REQUIRED_DATE_KWARGS}),
            ("--to", {"dest": "window_to", **REQUIRED_DATE_KWARGS}),
            int_arg("--crew-id"),
            int_arg("--crew-size", default=1),
            int_arg("--vehicle-id"),
            ("--day-start", {"default": "07:00", "help": "HH:MM"}),
            ("--day-end", {"default": "17:00", "help": "HH:MM"}),
        ),
    ),
    (
        "suggest-crews",
        "crews that could take a job then",
        (
            ("--kind", {"required": True, "choices": _KINDS}),
            ("--date", REQUIRED_DATE_KWARGS),
            ("--start", {"required": True, "help": "HH:MM"}),
            ("--end", {"required": True, "help": "HH:MM"}),
            int_arg("--min-members", default=1),
        ),
    ),
)

_BOARD_COMMANDS: tuple[CommandSpec, ...] = (
    ("day", "one date: jobs, deliveries, due items, away", (("--date", {"help": "ISO date"}),)),
    (
        "week",
        "seven day boards from a Monday",
        (("--week-start", {"required": True, "help": "Monday, ISO date"}),),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("planner", "slot"): bind(find_slot, required_dates=("window_from", "window_to")),
    ("planner", "suggest-crews"): bind(
        suggest_crews,
        required_dates=("on_date",),
        rename={"on_date": "date", "start_time": "start", "end_time": "end"},
    ),
    ("board", "day"): bind(day_board, today_dates=("on_date",), rename={"on_date": "date"}),
    ("board", "week"): bind(week_board, required_dates=("week_start",)),
}

register, register_reports, dispatch = cli_module(
    groups=(
        ("planner", "find slots and crews that pass every diary check", _PLANNER_COMMANDS),
        ("board", "day and week boards", _BOARD_COMMANDS),
    ),
    reports=(),
    handlers=_HANDLERS,
)
