"""CLI commands for the scheduling planner and day/week boards."""

from __future__ import annotations

import argparse

from standfast.board import day_board, week_board
from standfast.cli_args import Handler, bind, make_dispatch
from standfast.planner import find_slot, suggest_crews

_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    planner = sub.add_parser(
        "planner", help="find slots and crews that pass every diary check"
    ).add_subparsers(dest="subcommand", required=True)
    slot = planner.add_parser("slot", help="earliest workable window, or why none")
    slot.add_argument("--kind", required=True, choices=_KINDS)
    slot.add_argument("--duration-minutes", type=int, required=True)
    slot.add_argument("--from", dest="window_from", required=True, help="ISO YYYY-MM-DD")
    slot.add_argument("--to", dest="window_to", required=True, help="ISO YYYY-MM-DD")
    slot.add_argument("--crew-id", type=int)
    slot.add_argument("--crew-size", type=int, default=1)
    slot.add_argument("--vehicle-id", type=int)
    slot.add_argument("--day-start", default="07:00", help="HH:MM")
    slot.add_argument("--day-end", default="17:00", help="HH:MM")
    suggest = planner.add_parser("suggest-crews", help="crews that could take a job then")
    suggest.add_argument("--kind", required=True, choices=_KINDS)
    suggest.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    suggest.add_argument("--start", required=True, help="HH:MM")
    suggest.add_argument("--end", required=True, help="HH:MM")
    suggest.add_argument("--min-members", type=int, default=1)

    board = sub.add_parser("board", help="day and week boards").add_subparsers(
        dest="subcommand", required=True
    )
    day = board.add_parser("day", help="one date: jobs, deliveries, due items, away")
    day.add_argument("--date", help="ISO YYYY-MM-DD (default: today)")
    week = board.add_parser("week", help="seven day boards from a Monday")
    week.add_argument("--week-start", required=True, help="Monday, ISO YYYY-MM-DD")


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

dispatch = make_dispatch(_HANDLERS)
