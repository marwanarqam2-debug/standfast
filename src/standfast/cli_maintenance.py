"""CLI commands for maintenance schedules, service records and due reports."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.maintenance import (
    create_maintenance_schedule,
    get_maintenance_schedule,
    list_maintenance_schedules,
    list_service_records,
    record_service,
    set_maintenance_schedule_status,
)
from standfast.maintenance_reports import maintenance_due
from standfast.money import parse_money
from standfast.store import Database
from standfast.validate import parse_date

NOT_HANDLED = object()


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


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command != "maintenance":
        return NOT_HANDLED
    if subcommand == "add":
        return create_maintenance_schedule(
            db,
            actor=actor(args),
            service_kind=args.service,
            vehicle_id=args.vehicle_id,
            equipment_name=args.equipment,
            yard_id=args.yard_id,
            safety_critical=args.safety_critical,
            interval_days=args.interval_days,
            interval_km=args.interval_km,
            last_done_on=(
                parse_date(args.last_done, field="last done date") if args.last_done else None
            ),
            last_done_km=args.last_done_km,
            next_due_on=(
                parse_date(args.next_due, field="next due date") if args.next_due else None
            ),
            next_due_km=args.next_due_km,
            notes=args.notes,
        )
    if subcommand == "list":
        return list_maintenance_schedules(
            db,
            status=args.status,
            vehicle_id=args.vehicle_id,
            safety_critical=True if args.safety_critical else None,
        )
    if subcommand == "show":
        return get_maintenance_schedule(db, args.schedule_id)
    if subcommand == "status":
        return set_maintenance_schedule_status(
            db, actor=actor(args), schedule_id=args.schedule_id, status=args.status
        )
    if subcommand == "service":
        return record_service(
            db,
            actor=actor(args),
            schedule_id=args.schedule_id,
            serviced_on=parse_date(args.date, field="serviced date"),
            performed_by=args.performed_by,
            odometer_km=args.odometer_km,
            cost_cents=parse_money(args.cost, field="service cost"),
            notes=args.notes,
        )
    if subcommand == "records":
        return list_service_records(db, schedule_id=args.schedule_id)
    if subcommand == "due":
        return maintenance_due(
            db,
            as_of=parse_date(args.as_of, field="as-of date") if args.as_of else None,
            within_days=args.within_days,
            within_km=args.within_km,
            include_all=args.all,
        )
    return NOT_HANDLED
