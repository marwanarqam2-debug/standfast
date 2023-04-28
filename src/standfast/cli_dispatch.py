"""CLI commands for dispatch planning, routes and fuel."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch
from standfast.dispatch import (
    ROUTE_STATUSES,
    cancel_route,
    complete_route,
    confirm_route,
    get_route,
    list_routes,
    plan_route,
    set_grid,
)
from standfast.dispatch_optimise import (
    dispatch_board,
    driver_hours_report,
    optimise_assignments,
)
from standfast.fuel import fuel_report, list_fuel_logs, log_fuel
from standfast.money import parse_money
from standfast.validate import parse_date


def _ids(text: str) -> list[int]:
    return [int(part) for part in text.split(",") if part.strip()]


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    grid = sub.add_parser("grid", help="grid coordinates for routing").add_subparsers(
        dest="subcommand", required=True
    )
    set_cmd = grid.add_parser("set", help="set site/yard grid coordinates (metres)")
    set_cmd.add_argument("kind", choices=["site", "yard"])
    set_cmd.add_argument("record_id", type=int)
    set_cmd.add_argument("--x", type=int, required=True, help="metres east of origin")
    set_cmd.add_argument("--y", type=int, required=True, help="metres north of origin")

    route = sub.add_parser("route", help="dispatch route plans").add_subparsers(
        dest="subcommand", required=True
    )
    plan = route.add_parser("plan", help="sequence deliveries into a draft route")
    plan.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    plan.add_argument("--yard-id", type=int, required=True)
    plan.add_argument("--deliveries", required=True, help="comma-separated delivery ids")
    plan.add_argument("--vehicle-id", type=int)
    plan.add_argument("--driver-id", type=int)
    plan.add_argument("--start", default="07:00", help="HH:MM departure")
    optimise = route.add_parser("optimise", help="best vehicle assignment for a day (read-only)")
    optimise.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    optimise.add_argument("--yard-id", type=int, required=True)
    optimise.add_argument("--deliveries", required=True, help="comma-separated delivery ids")
    optimise.add_argument("--vehicles", required=True, help="comma-separated vehicle ids")
    optimise.add_argument("--start", default="07:00", help="HH:MM departure")
    show = route.add_parser("show", help="show a route plan")
    show.add_argument("route_id", type=int)
    listing = route.add_parser("list", help="list route plans")
    listing.add_argument("--date", help="ISO YYYY-MM-DD")
    listing.add_argument("--status", choices=list(ROUTE_STATUSES))
    for name, help_text in (
        ("confirm", "confirm a route (checks load, windows, driving cap)"),
        ("complete", "mark a confirmed route completed"),
    ):
        cmd = route.add_parser(name, help=help_text)
        cmd.add_argument("route_id", type=int)
    cancel = route.add_parser("cancel", help="cancel a route, freeing its deliveries")
    cancel.add_argument("route_id", type=int)
    cancel.add_argument("--reason", required=True)
    board = route.add_parser("board", help="routes plus unrouted deliveries for a date")
    board.add_argument("--date", help="ISO YYYY-MM-DD (default: today)")

    fuel = sub.add_parser("fuel", help="fuel and mileage log").add_subparsers(
        dest="subcommand", required=True
    )
    log = fuel.add_parser("log", help="record a fuel fill")
    log.add_argument("--vehicle-id", type=int, required=True)
    log.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    log.add_argument("--odometer-km", type=int, required=True)
    log.add_argument("--litres", required=True, help="decimal litres, e.g. 42.5")
    log.add_argument("--cost", required=True, help="decimal amount")
    log.add_argument("--full-tank", action="store_true", help="filled to full")
    log.add_argument("--notes")
    fuel_list = fuel.add_parser("list", help="list fuel fills")
    fuel_list.add_argument("--vehicle-id", type=int)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    hours = report.add_parser("driver-hours", help="driving minutes vs daily cap")
    hours.add_argument("--date", help="ISO YYYY-MM-DD (default: today)")
    fuel = report.add_parser("fuel", help="fuel cost and consumption per vehicle")
    fuel.add_argument("--vehicle-id", type=int)


def _litres_millilitres(text: str) -> int:
    cents = parse_money(text, field="litres")
    return cents * 10


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("grid", "set"): lambda db, args, actor: set_grid(
        db,
        actor=actor(args),
        kind=args.kind,
        record_id=args.record_id,
        x_metres=args.x,
        y_metres=args.y,
    ),
    ("route", "plan"): lambda db, args, actor: plan_route(
        db,
        actor=actor(args),
        plan_date=parse_date(args.date, field="plan date"),
        yard_id=args.yard_id,
        delivery_ids=_ids(args.deliveries),
        vehicle_id=args.vehicle_id,
        driver_member_id=args.driver_id,
        start_time=args.start,
    ),
    ("route", "optimise"): lambda db, args, actor: optimise_assignments(
        db,
        plan_date=parse_date(args.date, field="plan date"),
        yard_id=args.yard_id,
        delivery_ids=_ids(args.deliveries),
        vehicle_ids=_ids(args.vehicles),
        start_time=args.start,
    ),
    ("route", "show"): lambda db, args, actor: get_route(db, args.route_id),
    ("route", "list"): lambda db, args, actor: list_routes(
        db,
        plan_date=parse_date(args.date, field="plan date") if args.date else None,
        status=args.status,
    ),
    ("route", "confirm"): lambda db, args, actor: confirm_route(
        db, actor=actor(args), route_id=args.route_id
    ),
    ("route", "complete"): lambda db, args, actor: complete_route(
        db, actor=actor(args), route_id=args.route_id
    ),
    ("route", "cancel"): lambda db, args, actor: cancel_route(
        db, actor=actor(args), route_id=args.route_id, reason=args.reason
    ),
    ("route", "board"): lambda db, args, actor: dispatch_board(
        db, on_date=date_or_today(args.date, "date")
    ),
    ("fuel", "log"): lambda db, args, actor: log_fuel(
        db,
        actor=actor(args),
        vehicle_id=args.vehicle_id,
        logged_on=parse_date(args.date, field="fuel date"),
        odometer_km=args.odometer_km,
        litres_millilitres=_litres_millilitres(args.litres),
        cost_cents=parse_money(args.cost, field="fuel cost"),
        full_tank=args.full_tank,
        notes=args.notes,
    ),
    ("fuel", "list"): lambda db, args, actor: list_fuel_logs(db, vehicle_id=args.vehicle_id),
    ("report", "driver-hours"): lambda db, args, actor: driver_hours_report(
        db, on_date=date_or_today(args.date, "date")
    ),
    ("report", "fuel"): lambda db, args, actor: fuel_report(db, vehicle_id=args.vehicle_id),
}

dispatch = make_dispatch(_HANDLERS)
