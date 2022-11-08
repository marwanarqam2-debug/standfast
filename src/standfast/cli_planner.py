"""CLI commands for the scheduling planner and day/week boards."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.board import day_board, week_board
from standfast.cli_args import date_or_today
from standfast.planner import find_slot, suggest_crews
from standfast.store import Database
from standfast.validate import parse_date

NOT_HANDLED = object()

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


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "planner":
        if subcommand == "slot":
            return find_slot(
                db,
                kind=args.kind,
                duration_minutes=args.duration_minutes,
                window_from=parse_date(args.window_from, field="window start"),
                window_to=parse_date(args.window_to, field="window end"),
                crew_id=args.crew_id,
                crew_size=args.crew_size,
                vehicle_id=args.vehicle_id,
                day_start=args.day_start,
                day_end=args.day_end,
            )
        if subcommand == "suggest-crews":
            return suggest_crews(
                db,
                kind=args.kind,
                on_date=parse_date(args.date, field="job date"),
                start_time=args.start,
                end_time=args.end,
                min_members=args.min_members,
            )
    if command == "board":
        if subcommand == "day":
            return day_board(db, on_date=date_or_today(args.date, "board date"))
        if subcommand == "week":
            return week_board(db, week_start=parse_date(args.week_start, field="week start"))
    return NOT_HANDLED
