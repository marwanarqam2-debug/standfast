"""CLI commands for dispatch planning, routes and fuel."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, add_group, add_reports, date_or_today, make_dispatch
from standfast.dispatch import (
    ROUTE_STATUSES,
    cancel_route,
    complete_route,
    confirm_route,
    get_route,
    list_routes,
    plan_route,
    replan_route,
    set_grid,
)
from standfast.dispatch_optimise import (
    dispatch_board,
    driver_hours_report,
    optimise_assignments,
)
from standfast.fuel import fuel_monthly_report, fuel_report, list_fuel_logs, log_fuel
from standfast.money import parse_money
from standfast.validate import parse_date


def _ids(text: str) -> list[int]:
    return [int(part) for part in text.split(",") if part.strip()]


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    date_arg = {"required": True, "help": "ISO YYYY-MM-DD"}
    add_group(
        sub,
        "grid",
        "grid coordinates for routing",
        (
            (
                "set",
                "set site/yard grid coordinates (metres)",
                (
                    ("kind", {"choices": ["site", "yard"]}),
                    ("record_id", {"type": int}),
                    ("--x", {"type": int, "required": True, "help": "metres east of origin"}),
                    ("--y", {"type": int, "required": True, "help": "metres north of origin"}),
                ),
            ),
        ),
    )
    add_group(
        sub,
        "route",
        "dispatch route plans",
        (
            (
                "plan",
                "sequence deliveries into a draft route",
                (
                    ("--date", date_arg),
                    ("--yard-id", {"type": int, "required": True}),
                    (
                        "--deliveries",
                        {"required": True, "help": "comma-separated delivery ids"},
                    ),
                    ("--vehicle-id", {"type": int}),
                    ("--driver-id", {"type": int}),
                    ("--start", {"default": "07:00", "help": "HH:MM departure"}),
                ),
            ),
            (
                "optimise",
                "best vehicle assignment for a day (read-only)",
                (
                    ("--date", date_arg),
                    ("--yard-id", {"type": int, "required": True}),
                    (
                        "--deliveries",
                        {"required": True, "help": "comma-separated delivery ids"},
                    ),
                    (
                        "--vehicles",
                        {"required": True, "help": "comma-separated vehicle ids"},
                    ),
                    ("--start", {"default": "07:00", "help": "HH:MM departure"}),
                ),
            ),
            ("show", "show a route plan", (("route_id", {"type": int}),)),
            (
                "list",
                "list route plans",
                (
                    ("--date", {"help": "ISO YYYY-MM-DD"}),
                    ("--status", {"choices": list(ROUTE_STATUSES)}),
                ),
            ),
            (
                "confirm",
                "confirm a route (checks load, windows, driving cap)",
                (("route_id", {"type": int}),),
            ),
            (
                "complete",
                "mark a confirmed route completed",
                (("route_id", {"type": int}),),
            ),
            (
                "cancel",
                "cancel a route, freeing its deliveries",
                (("route_id", {"type": int}), ("--reason", {"required": True})),
            ),
            (
                "replan",
                "cancel and re-sequence a route as a fresh draft",
                (
                    ("route_id", {"type": int}),
                    ("--reason", {"required": True}),
                    ("--vehicle-id", {"type": int}),
                    ("--driver-id", {"type": int}),
                    ("--start", {"help": "HH:MM departure"}),
                ),
            ),
            (
                "board",
                "routes plus unrouted deliveries for a date",
                (("--date", {"help": "ISO YYYY-MM-DD (default: today)"}),),
            ),
        ),
    )
    add_group(
        sub,
        "fuel",
        "fuel and mileage log",
        (
            (
                "log",
                "record a fuel fill",
                (
                    ("--vehicle-id", {"type": int, "required": True}),
                    ("--date", date_arg),
                    ("--odometer-km", {"type": int, "required": True}),
                    ("--litres", {"required": True, "help": "decimal litres, e.g. 42.5"}),
                    ("--cost", {"required": True, "help": "decimal amount"}),
                    ("--full-tank", {"action": "store_true", "help": "filled to full"}),
                    ("--notes", {}),
                ),
            ),
            ("list", "list fuel fills", (("--vehicle-id", {"type": int}),)),
        ),
    )


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(
        report,
        (
            (
                "driver-hours",
                "driving minutes vs daily cap",
                (("--date", {"help": "ISO YYYY-MM-DD (default: today)"}),),
            ),
            (
                "fuel",
                "fuel cost and consumption per vehicle",
                (("--vehicle-id", {"type": int}),),
            ),
            (
                "fuel-monthly",
                "fuel cost by month for a year",
                (("--year", {"type": int, "required": True}),),
            ),
        ),
    )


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
    ("route", "replan"): lambda db, args, actor: replan_route(
        db,
        actor=actor(args),
        route_id=args.route_id,
        reason=args.reason,
        vehicle_id=args.vehicle_id,
        driver_member_id=args.driver_id,
        start_time=args.start,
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
    ("report", "fuel-monthly"): lambda db, args, actor: fuel_monthly_report(db, year=args.year),
}

dispatch = make_dispatch(_HANDLERS)
