"""CLI commands for maintenance schedules, service records and due reports."""

from __future__ import annotations

import argparse

from standfast.analytics.maintenance import maintenance_due
from standfast.cli_args import Handler, bind, make_dispatch
from standfast.maintenance import (
    create_maintenance_schedule,
    get_maintenance_schedule,
    list_maintenance_schedules,
    list_service_records,
    record_service,
    set_maintenance_schedule_status,
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    schedule = sub.add_parser(
        "maintenance", help="vehicle and equipment maintenance"
    ).add_subparsers(dest="subcommand", required=True)
    add = schedule.add_parser("add", help="add a service schedule")
    add.add_argument("--service", required=True, help="service kind, e.g. mot")
    add.add_argument("--vehicle-id", type=int)
    add.add_argument("--equipment", help="equipment name, e.g. 'Forklift FL-2'")
    add.add_argument("--yard-id", type=int)
    add.add_argument(
        "--safety-critical",
        action="store_true",
        help="overdue safety-critical vehicle services block job/delivery planning",
    )
    add.add_argument("--interval-days", type=int)
    add.add_argument("--interval-km", type=int)
    add.add_argument("--last-done", help="last service date, ISO YYYY-MM-DD")
    add.add_argument("--last-done-km", type=int)
    add.add_argument("--next-due", help="next due date (default: last done + interval)")
    add.add_argument("--next-due-km", type=int)
    add.add_argument("--notes")
    listing = schedule.add_parser("list", help="list maintenance schedules")
    listing.add_argument("--status", choices=["active", "inactive"])
    listing.add_argument("--vehicle-id", type=int)
    listing.add_argument("--safety-critical", action="store_true")
    show = schedule.add_parser("show", help="show a schedule with its service records")
    show.add_argument("schedule_id", type=int)
    status = schedule.add_parser("status", help="activate or deactivate a schedule")
    status.add_argument("schedule_id", type=int)
    status.add_argument("status", choices=["active", "inactive"])
    service = schedule.add_parser("service", help="record a completed service")
    service.add_argument("schedule_id", type=int)
    service.add_argument("--date", required=True, help="serviced date, ISO YYYY-MM-DD")
    service.add_argument("--performed-by", required=True)
    service.add_argument("--odometer-km", type=int)
    service.add_argument("--cost", default="0", help="decimal amount")
    service.add_argument("--notes")
    records = schedule.add_parser("records", help="service records for a schedule")
    records.add_argument("schedule_id", type=int)
    due = schedule.add_parser("due", help="overdue and soon-due services")
    due.add_argument("--as-of", help="ISO date (default: today)")
    due.add_argument("--within-days", type=int, default=30)
    due.add_argument("--within-km", type=int, default=1000)
    due.add_argument("--all", action="store_true", help="include healthy schedules")


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("maintenance", "add"): bind(
        create_maintenance_schedule,
        dates=("last_done_on", "next_due_on"),
        rename={
            "service_kind": "service",
            "equipment_name": "equipment",
            "last_done_on": "last_done",
            "next_due_on": "next_due",
        },
    ),
    ("maintenance", "list"): lambda db, args, actor: list_maintenance_schedules(
        db,
        status=args.status,
        vehicle_id=args.vehicle_id,
        safety_critical=True if args.safety_critical else None,
    ),
    ("maintenance", "show"): bind(get_maintenance_schedule),
    ("maintenance", "status"): bind(set_maintenance_schedule_status),
    ("maintenance", "service"): bind(
        record_service,
        required_dates=("serviced_on",),
        money=("cost_cents",),
        rename={"serviced_on": "date", "cost_cents": "cost"},
    ),
    ("maintenance", "records"): bind(list_service_records),
    ("maintenance", "due"): bind(maintenance_due, dates=("as_of",), rename={"include_all": "all"}),
}

dispatch = make_dispatch(_HANDLERS)
