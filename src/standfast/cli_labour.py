"""CLI commands for timesheets, leave and availability."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import optional_date
from standfast.labour_reports import (
    design_variance_report,
    hire_labour_margin_report,
    labour_cost_report,
    payroll_export,
)
from standfast.leave import (
    add_exception,
    cancel_leave,
    decide_leave,
    list_exceptions,
    list_leave,
    remove_exception,
    request_leave,
)
from standfast.leave_reports import availability_calendar, leave_balance_report
from standfast.store import Database
from standfast.timesheet_lifecycle import (
    approve_timesheet,
    create_crew_week,
    mark_timesheet_paid,
    reject_timesheet,
    submit_timesheet,
)
from standfast.timesheets import (
    add_entry,
    create_timesheet,
    get_timesheet,
    list_timesheets,
    remove_entry,
)
from standfast.validate import parse_date

NOT_HANDLED = object()


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    sheet = sub.add_parser("timesheet", help="crew timesheets and payroll").add_subparsers(
        dest="subcommand", required=True
    )
    create = sheet.add_parser("create", help="open a member's week (Monday start)")
    create.add_argument("--member-id", type=int, required=True)
    create.add_argument("--week-start", required=True, help="Monday, ISO YYYY-MM-DD")
    entry = sheet.add_parser("add-entry", help="record minutes (overtime auto-split)")
    entry.add_argument("timesheet_id", type=int)
    entry.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    entry.add_argument("--minutes", type=int, required=True)
    entry.add_argument(
        "--kind",
        default="standard",
        choices=["standard", "overtime", "travel", "training", "sick", "holiday"],
    )
    entry.add_argument("--job-id", type=int)
    entry.add_argument("--notes")
    remove = sheet.add_parser("remove-entry", help="delete an entry from a draft sheet")
    remove.add_argument("timesheet_id", type=int)
    remove.add_argument("entry_id", type=int)
    for name, help_text in (
        ("submit", "submit for approval"),
        ("approve", "approve (not the submitter)"),
        ("pay", "mark paid after payroll ran"),
        ("show", "show one timesheet with entries"),
    ):
        cmd = sheet.add_parser(name, help=help_text)
        cmd.add_argument("timesheet_id", type=int)
    reject = sheet.add_parser("reject", help="reject with a reason (not the submitter)")
    reject.add_argument("timesheet_id", type=int)
    reject.add_argument("--reason", required=True)
    listing = sheet.add_parser("list", help="list timesheets")
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--week-start", help="Monday, ISO YYYY-MM-DD")
    listing.add_argument("--status", choices=["draft", "submitted", "approved", "rejected", "paid"])
    payroll = sheet.add_parser("payroll", help="approved sheets for a week as CSV")
    payroll.add_argument("--week-start", required=True, help="Monday, ISO YYYY-MM-DD")
    payroll.add_argument("--out", help="write CSV to this file (0600, refuses overwrite)")
    payroll.add_argument("--overwrite", action="store_true")

    leave = sub.add_parser("leave", help="crew leave records").add_subparsers(
        dest="subcommand", required=True
    )
    request = leave.add_parser("request", help="request leave")
    request.add_argument("--member-id", type=int, required=True)
    request.add_argument(
        "--kind", required=True, choices=["holiday", "sick", "training", "unpaid", "other"]
    )
    request.add_argument("--from", dest="starts_on", required=True, help="ISO YYYY-MM-DD")
    request.add_argument("--to", dest="ends_on", required=True, help="ISO YYYY-MM-DD")
    request.add_argument("--reason")
    for name, help_text in (
        ("approve", "approve (not the requester); reports diary clashes"),
        ("cancel", "cancel a pending or approved record"),
    ):
        cmd = leave.add_parser(name, help=help_text)
        cmd.add_argument("leave_id", type=int)
        cmd.add_argument("--reason", required=(name == "cancel"))
    reject_leave = leave.add_parser("reject", help="reject with a reason")
    reject_leave.add_argument("leave_id", type=int)
    reject_leave.add_argument("--reason", required=True)
    listing = leave.add_parser("list", help="list leave records")
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--status", choices=["pending", "approved", "rejected", "cancelled"])
    listing.add_argument("--from", dest="date_from", help="ISO YYYY-MM-DD")
    listing.add_argument("--to", dest="date_to", help="ISO YYYY-MM-DD")

    availability = sub.add_parser(
        "availability", help="partial-day unavailability and calendars"
    ).add_subparsers(dest="subcommand", required=True)
    add = availability.add_parser("add", help="mark a member unavailable")
    add.add_argument("--member-id", type=int, required=True)
    add.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    add.add_argument("--reason", required=True)
    add.add_argument("--start", help="HH:MM; omit both times for all day")
    add.add_argument("--end", help="HH:MM")
    remove = availability.add_parser("remove", help="remove an exception")
    remove.add_argument("exception_id", type=int)
    listing = availability.add_parser("list", help="list exceptions")
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--from", dest="date_from", help="ISO YYYY-MM-DD")
    calendar = availability.add_parser("calendar", help="one crew's week")
    calendar.add_argument("--crew-id", type=int, required=True)
    calendar.add_argument("--week-start", required=True, help="Monday, ISO YYYY-MM-DD")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    cost = report.add_parser("labour-cost", help="approved labour minutes and cost")
    cost.add_argument(
        "--group-by",
        default="week",
        choices=["job", "hire", "customer", "week", "member"],
    )
    cost.add_argument("--from", dest="date_from", help="ISO YYYY-MM-DD")
    cost.add_argument("--to", dest="date_to", help="ISO YYYY-MM-DD")
    variance = report.add_parser("design-variance", help="actual crew minutes vs design estimate")
    report.add_parser("hire-margin", help="invoiced revenue vs labour cost per hire")
    variance.add_argument("--hire-id", type=int)
    balance = report.add_parser("leave-balance", help="approved leave days by member/kind")
    balance.add_argument("--year", type=int, required=True)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "timesheet":
        if subcommand == "crew-week":
            return create_crew_week(
                db,
                actor=actor(args),
                crew_id=args.crew_id,
                week_start=parse_date(args.week_start, field="week start"),
            )
        if subcommand == "create":
            return create_timesheet(
                db,
                actor=actor(args),
                member_id=args.member_id,
                week_start=parse_date(args.week_start, field="week start"),
            )
        if subcommand == "add-entry":
            return add_entry(
                db,
                actor=actor(args),
                timesheet_id=args.timesheet_id,
                entry_date=parse_date(args.date, field="entry date"),
                minutes=args.minutes,
                kind=args.kind,
                job_id=args.job_id,
                notes=args.notes,
            )
        if subcommand == "remove-entry":
            return remove_entry(
                db, actor=actor(args), timesheet_id=args.timesheet_id, entry_id=args.entry_id
            )
        if subcommand == "submit":
            return submit_timesheet(db, actor=actor(args), timesheet_id=args.timesheet_id)
        if subcommand == "approve":
            return approve_timesheet(db, actor=actor(args), timesheet_id=args.timesheet_id)
        if subcommand == "reject":
            return reject_timesheet(
                db, actor=actor(args), timesheet_id=args.timesheet_id, reason=args.reason
            )
        if subcommand == "pay":
            return mark_timesheet_paid(db, actor=actor(args), timesheet_id=args.timesheet_id)
        if subcommand == "show":
            return get_timesheet(db, args.timesheet_id)
        if subcommand == "list":
            return list_timesheets(
                db,
                member_id=args.member_id,
                week_start=optional_date(args.week_start, "week start"),
                status=args.status,
            )
        if subcommand == "payroll":
            return payroll_export(
                db,
                actor=actor(args),
                week_start=parse_date(args.week_start, field="week start"),
                out_path=args.out,
                overwrite=args.overwrite,
            )

    if command == "leave":
        if subcommand == "request":
            return request_leave(
                db,
                actor=actor(args),
                member_id=args.member_id,
                kind=args.kind,
                starts_on=parse_date(args.starts_on, field="leave start"),
                ends_on=parse_date(args.ends_on, field="leave end"),
                reason=args.reason,
            )
        if subcommand == "approve":
            return decide_leave(
                db, actor=actor(args), leave_id=args.leave_id, approve=True, reason=args.reason
            )
        if subcommand == "reject":
            return decide_leave(
                db, actor=actor(args), leave_id=args.leave_id, approve=False, reason=args.reason
            )
        if subcommand == "cancel":
            return cancel_leave(db, actor=actor(args), leave_id=args.leave_id, reason=args.reason)
        if subcommand == "list":
            return list_leave(
                db,
                member_id=args.member_id,
                status=args.status,
                date_from=optional_date(args.date_from, "from date"),
                date_to=optional_date(args.date_to, "to date"),
            )

    if command == "availability":
        if subcommand == "add":
            return add_exception(
                db,
                actor=actor(args),
                member_id=args.member_id,
                exception_date=parse_date(args.date, field="exception date"),
                reason=args.reason,
                start_time=args.start,
                end_time=args.end,
            )
        if subcommand == "remove":
            return remove_exception(db, actor=actor(args), exception_id=args.exception_id)
        if subcommand == "list":
            return list_exceptions(
                db,
                member_id=args.member_id,
                date_from=optional_date(args.date_from, "from date"),
            )
        if subcommand == "calendar":
            return availability_calendar(
                db,
                crew_id=args.crew_id,
                week_start=parse_date(args.week_start, field="week start"),
            )

    if command == "report":
        if subcommand == "labour-cost":
            return labour_cost_report(
                db,
                group_by=args.group_by,
                date_from=optional_date(args.date_from, "from date"),
                date_to=optional_date(args.date_to, "to date"),
            )
        if subcommand == "hire-margin":
            return hire_labour_margin_report(db)
        if subcommand == "design-variance":
            return design_variance_report(db, hire_id=args.hire_id)
        if subcommand == "leave-balance":
            return leave_balance_report(db, year=args.year)

    return NOT_HANDLED
