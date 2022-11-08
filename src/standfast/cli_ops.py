"""CLI commands for crews, vehicles, jobs and inspections.

Kept apart from :mod:`standfast.cli` so each module stays readable; the
main parser registers these subcommands and offers every invocation here
first. Returning :data:`NOT_HANDLED` means the command belongs to the
main CLI. All rules live in the domain services -- this module only
parses arguments (including the ``severity:description`` defect and
``Name:role`` member shorthands) and passes them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import date_or_today, optional_date
from standfast.diary import get_job, list_jobs, overdue_jobs
from standfast.errors import ValidationError
from standfast.inspections import inspection_due, list_inspections, record_inspection
from standfast.jobs import cancel_job, complete_job, reschedule_job, schedule_job, start_job
from standfast.money import parse_money
from standfast.store import Database
from standfast.validate import parse_date
from standfast.workforce import (
    add_crew_member,
    create_crew,
    create_vehicle,
    list_crews,
    list_members,
    list_vehicles,
    set_member_rate,
)

NOT_HANDLED = object()


def _parse_defects(values: list[str] | None) -> list[tuple[str, str]]:
    defects = []
    for value in values or []:
        severity, sep, description = value.partition(":")
        if not sep or not description.strip():
            raise ValidationError(
                f"defect must be 'severity:description': {value!r}",
                code="defect_format_invalid",
            )
        defects.append((description.strip(), severity.strip()))
    return defects


def _parse_members(values: list[str] | None) -> list[tuple[str, str]]:
    members = []
    for value in values or []:
        name, sep, role = value.rpartition(":")
        if not sep or not name.strip() or not role.strip():
            raise ValidationError(
                f"member must be 'Name:role': {value!r}", code="member_format_invalid"
            )
        members.append((name.strip(), role.strip()))
    return members


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    crew = sub.add_parser("crew", help="manage scaffolding crews").add_subparsers(
        dest="subcommand", required=True
    )
    add = crew.add_parser("add", help="add a crew")
    add.add_argument("--name", required=True)
    add.add_argument(
        "--member",
        action="append",
        metavar="NAME:ROLE",
        help="crew member, repeatable; roles: supervisor, advanced, scaffolder, labourer, driver",
    )
    add.add_argument("--notes")
    listing = crew.add_parser("list", help="list crews with member counts")
    listing.add_argument("--status", choices=["active", "inactive"])
    member_add = crew.add_parser("member-add", help="add a member to a crew")
    member_add.add_argument("crew_id", type=int)
    member_add.add_argument("--name", required=True)
    member_add.add_argument(
        "--role",
        default="scaffolder",
        choices=["supervisor", "advanced", "scaffolder", "labourer", "driver"],
    )
    member_add.add_argument("--phone")
    member_add.add_argument("--hourly-rate", help="decimal amount, e.g. 24.00")
    member_add.add_argument(
        "--overtime-multiplier-bp",
        type=int,
        default=15000,
        help="15000 = time-and-a-half",
    )
    member_rate = crew.add_parser("member-rate", help="set a member's pay rate")
    member_rate.add_argument("member_id", type=int)
    member_rate.add_argument("--hourly-rate", required=True, help="decimal amount")
    member_rate.add_argument("--overtime-multiplier-bp", type=int)
    members = crew.add_parser("members", help="list crew members with rates")
    members.add_argument("--crew-id", type=int)

    vehicle = sub.add_parser("vehicle", help="manage vehicles").add_subparsers(
        dest="subcommand", required=True
    )
    add = vehicle.add_parser("add", help="add a vehicle")
    add.add_argument("--registration", required=True)
    add.add_argument(
        "--kind",
        default="truck",
        choices=["truck", "flatbed", "van", "pickup", "other"],
    )
    add.add_argument("--capacity-kg", type=int, default=0, help="legacy name for payload")
    add.add_argument(
        "--payload-kg",
        type=int,
        help="legal load limit checked when loading deliveries",
    )
    add.add_argument("--volume-litres", type=int, default=0, help="load volume in litres")
    add.add_argument("--notes")
    listing = vehicle.add_parser("list", help="list vehicles")
    listing.add_argument("--status", choices=["active", "maintenance", "retired"])

    job = sub.add_parser("job", help="schedule and run jobs").add_subparsers(
        dest="subcommand", required=True
    )
    schedule = job.add_parser("schedule", help="book a job in the diary")
    schedule.add_argument(
        "--kind",
        required=True,
        choices=["erect", "dismantle", "inspect", "deliver", "collect", "repair"],
    )
    schedule.add_argument("--date", required=True, help="ISO date YYYY-MM-DD")
    schedule.add_argument("--start", required=True, help="24-hour time HH:MM")
    schedule.add_argument("--end", required=True, help="24-hour time HH:MM")
    schedule.add_argument("--hire-id", type=int)
    schedule.add_argument("--customer-id", type=int)
    schedule.add_argument("--site-id", type=int)
    schedule.add_argument("--crew-id", type=int)
    schedule.add_argument("--vehicle-id", type=int)
    schedule.add_argument(
        "--permit-required",
        action="store_true",
        help="job cannot start without an approved permit covering its date",
    )
    schedule.add_argument(
        "--rams-required",
        action="store_true",
        help="job cannot start without an approved risk assessment",
    )
    schedule.add_argument("--notes")
    listing = job.add_parser("list", help="list jobs in the diary")
    listing.add_argument("--from", dest="date_from", help="ISO date YYYY-MM-DD")
    listing.add_argument("--to", dest="date_to", help="ISO date YYYY-MM-DD")
    listing.add_argument("--crew-id", type=int)
    listing.add_argument("--vehicle-id", type=int)
    listing.add_argument("--status", choices=["scheduled", "in_progress", "completed", "cancelled"])
    listing.add_argument(
        "--kind",
        choices=["erect", "dismantle", "inspect", "deliver", "collect", "repair"],
    )
    listing.add_argument("--hire-id", type=int)
    show = job.add_parser("show", help="show one job")
    show.add_argument("job_id", type=int)
    reschedule = job.add_parser("reschedule", help="move a scheduled job")
    reschedule.add_argument("job_id", type=int)
    reschedule.add_argument("--date", required=True, help="ISO date YYYY-MM-DD")
    reschedule.add_argument("--start", required=True, help="24-hour time HH:MM")
    reschedule.add_argument("--end", required=True, help="24-hour time HH:MM")
    reschedule.add_argument("--crew-id", type=int)
    reschedule.add_argument("--vehicle-id", type=int)
    cancel = job.add_parser("cancel", help="cancel a scheduled or in-progress job")
    cancel.add_argument("job_id", type=int)
    cancel.add_argument("--reason")
    start = job.add_parser("start", help="start a scheduled job")
    start.add_argument("job_id", type=int)
    complete = job.add_parser("complete", help="complete an in-progress job")
    complete.add_argument("job_id", type=int)
    complete.add_argument(
        "--inspection-result",
        choices=["pass", "fail", "advisory"],
        help="inspect jobs only: record the inspection on completion",
    )
    complete.add_argument(
        "--defect",
        action="append",
        metavar="SEVERITY:DESCRIPTION",
        help="defect found, repeatable; severities: minor, major, critical",
    )
    complete.add_argument("--inspection-notes")
    complete.add_argument("--next-due", help="bring next inspection forward (ISO date)")
    complete.add_argument("--override-reason")
    complete.add_argument("--inspected-on", help="inspection date (default: today)")

    inspection = sub.add_parser("inspection", help="statutory scaffold inspections").add_subparsers(
        dest="subcommand", required=True
    )
    record = inspection.add_parser("record", help="record an inspection")
    record.add_argument("--hire-id", type=int, required=True)
    record.add_argument("--date", required=True, help="inspection date, ISO YYYY-MM-DD")
    record.add_argument("--result", required=True, choices=["pass", "fail", "advisory"])
    record.add_argument(
        "--defect",
        action="append",
        metavar="SEVERITY:DESCRIPTION",
        help="defect found, repeatable; severities: minor, major, critical",
    )
    record.add_argument("--next-due", help="bring next inspection forward (ISO date)")
    record.add_argument("--override-reason")
    record.add_argument("--notes")
    listing = inspection.add_parser("list", help="inspection history for a hire")
    listing.add_argument("--hire-id", type=int, required=True)
    due = inspection.add_parser("due", help="inspections due or overdue")
    due.add_argument("--as-of", help="ISO date (default: today)")
    due.add_argument(
        "--within-days", type=int, default=0, help="also show inspections due within this many days"
    )


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "crew":
        if subcommand == "add":
            return create_crew(
                db,
                actor=actor(args),
                name=args.name,
                members=_parse_members(args.member),
                notes=args.notes,
            )
        if subcommand == "list":
            return list_crews(db, status=args.status)
        if subcommand == "member-add":
            return add_crew_member(
                db,
                actor=actor(args),
                crew_id=args.crew_id,
                name=args.name,
                role=args.role,
                phone=args.phone,
                hourly_rate_cents=(
                    parse_money(args.hourly_rate, field="hourly rate") if args.hourly_rate else 0
                ),
                overtime_multiplier_bp=args.overtime_multiplier_bp,
            )
        if subcommand == "member-rate":
            return set_member_rate(
                db,
                actor=actor(args),
                member_id=args.member_id,
                hourly_rate_cents=parse_money(args.hourly_rate, field="hourly rate"),
                overtime_multiplier_bp=args.overtime_multiplier_bp,
            )
        if subcommand == "members":
            return list_members(db, crew_id=args.crew_id)

    if command == "vehicle":
        if subcommand == "add":
            return create_vehicle(
                db,
                actor=actor(args),
                registration=args.registration,
                kind=args.kind,
                capacity_kg=args.capacity_kg,
                payload_kg=args.payload_kg,
                volume_litres=args.volume_litres,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_vehicles(db, status=args.status)

    if command == "job":
        if subcommand == "schedule":
            return schedule_job(
                db,
                actor=actor(args),
                kind=args.kind,
                scheduled_date=parse_date(args.date, field="job date"),
                start_time=args.start,
                end_time=args.end,
                hire_id=args.hire_id,
                customer_id=args.customer_id,
                site_id=args.site_id,
                crew_id=args.crew_id,
                vehicle_id=args.vehicle_id,
                permit_required=args.permit_required,
                rams_required=args.rams_required,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_jobs(
                db,
                date_from=optional_date(args.date_from, "from date"),
                date_to=optional_date(args.date_to, "to date"),
                crew_id=args.crew_id,
                vehicle_id=args.vehicle_id,
                status=args.status,
                kind=args.kind,
                hire_id=args.hire_id,
            )
        if subcommand == "show":
            return get_job(db, args.job_id)
        if subcommand == "reschedule":
            return reschedule_job(
                db,
                actor=actor(args),
                job_id=args.job_id,
                scheduled_date=parse_date(args.date, field="job date"),
                start_time=args.start,
                end_time=args.end,
                crew_id=args.crew_id,
                vehicle_id=args.vehicle_id,
            )
        if subcommand == "cancel":
            return cancel_job(db, actor=actor(args), job_id=args.job_id, reason=args.reason)
        if subcommand == "start":
            return start_job(db, actor=actor(args), job_id=args.job_id)
        if subcommand == "complete":
            return complete_job(
                db,
                actor=actor(args),
                job_id=args.job_id,
                inspection_result=args.inspection_result,
                inspection_defects=_parse_defects(args.defect),
                inspection_notes=args.inspection_notes,
                inspection_next_due=parse_date(args.next_due, field="next due date")
                if args.next_due
                else None,
                inspection_override_reason=args.override_reason,
                inspected_on=parse_date(args.inspected_on, field="inspection date")
                if args.inspected_on
                else None,
            )

    if command == "inspection":
        if subcommand == "record":
            return record_inspection(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                inspected_on=parse_date(args.date, field="inspection date"),
                result=args.result,
                defects=_parse_defects(args.defect),
                next_due_date=parse_date(args.next_due, field="next due date")
                if args.next_due
                else None,
                override_reason=args.override_reason,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_inspections(db, hire_id=args.hire_id)
        if subcommand == "due":
            return inspection_due(
                db,
                as_of=date_or_today(args.as_of, "as-of date"),
                within_days=args.within_days,
            )

    if command == "report" and subcommand == "jobs-overdue":
        return overdue_jobs(
            db,
            as_of=date_or_today(args.as_of, "as-of date"),
        )

    return NOT_HANDLED
