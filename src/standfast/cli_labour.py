"""CLI commands for timesheets, leave and availability."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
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

_TIMESHEET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "open a member's week (Monday start)",
        (
            ("--member-id", {"type": int, "required": True}),
            ("--week-start", {"required": True, "help": "Monday, ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "add-entry",
        "record minutes (overtime auto-split)",
        (
            ("timesheet_id", {"type": int}),
            ("--date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--minutes", {"type": int, "required": True}),
            (
                "--kind",
                {
                    "default": "standard",
                    "choices": ["standard", "overtime", "travel", "training", "sick", "holiday"],
                },
            ),
            ("--job-id", {"type": int}),
            ("--notes", {}),
        ),
    ),
    (
        "remove-entry",
        "delete an entry from a draft sheet",
        (("timesheet_id", {"type": int}), ("entry_id", {"type": int})),
    ),
    ("submit", "submit for approval", (("timesheet_id", {"type": int}),)),
    ("approve", "approve (not the submitter)", (("timesheet_id", {"type": int}),)),
    ("pay", "mark paid after payroll ran", (("timesheet_id", {"type": int}),)),
    ("show", "show one timesheet with entries", (("timesheet_id", {"type": int}),)),
    (
        "reject",
        "reject with a reason (not the submitter)",
        (("timesheet_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "list",
        "list timesheets",
        (
            ("--member-id", {"type": int}),
            ("--week-start", {"help": "Monday, ISO YYYY-MM-DD"}),
            ("--status", {"choices": ["draft", "submitted", "approved", "rejected", "paid"]}),
        ),
    ),
    (
        "payroll",
        "approved sheets for a week as CSV",
        (
            ("--week-start", {"required": True, "help": "Monday, ISO YYYY-MM-DD"}),
            ("--out", {"help": "write CSV to this file (0600, refuses overwrite)"}),
            ("--overwrite", {"action": "store_true"}),
        ),
    ),
)

_LEAVE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "request",
        "request leave",
        (
            ("--member-id", {"type": int, "required": True}),
            (
                "--kind",
                {"required": True, "choices": ["holiday", "sick", "training", "unpaid", "other"]},
            ),
            ("--from", {"dest": "starts_on", "required": True, "help": "ISO YYYY-MM-DD"}),
            ("--to", {"dest": "ends_on", "required": True, "help": "ISO YYYY-MM-DD"}),
            ("--reason", {}),
        ),
    ),
    (
        "approve",
        "approve (not the requester); reports diary clashes",
        (("leave_id", {"type": int}), ("--reason", {})),
    ),
    (
        "cancel",
        "cancel a pending or approved record",
        (("leave_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "reject",
        "reject with a reason",
        (("leave_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "list",
        "list leave records",
        (
            ("--member-id", {"type": int}),
            ("--status", {"choices": ["pending", "approved", "rejected", "cancelled"]}),
            ("--from", {"dest": "date_from", "help": "ISO YYYY-MM-DD"}),
            ("--to", {"dest": "date_to", "help": "ISO YYYY-MM-DD"}),
        ),
    ),
)

_AVAILABILITY_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "mark a member unavailable",
        (
            ("--member-id", {"type": int, "required": True}),
            ("--date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--reason", {"required": True}),
            ("--start", {"help": "HH:MM; omit both times for all day"}),
            ("--end", {"help": "HH:MM"}),
        ),
    ),
    ("remove", "remove an exception", (("exception_id", {"type": int}),)),
    (
        "list",
        "list exceptions",
        (
            ("--member-id", {"type": int}),
            ("--from", {"dest": "date_from", "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "calendar",
        "one crew's week",
        (
            ("--crew-id", {"type": int, "required": True}),
            ("--week-start", {"required": True, "help": "Monday, ISO YYYY-MM-DD"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "labour-cost",
        "approved labour minutes and cost",
        (
            (
                "--group-by",
                {"default": "week", "choices": ["job", "hire", "customer", "week", "member"]},
            ),
            ("--from", {"dest": "date_from", "help": "ISO YYYY-MM-DD"}),
            ("--to", {"dest": "date_to", "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    ("design-variance", "actual crew minutes vs design estimate", (("--hire-id", {"type": int}),)),
    ("hire-margin", "invoiced revenue vs labour cost per hire", ()),
    (
        "leave-balance",
        "approved leave days by member/kind",
        (("--year", {"type": int, "required": True}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "timesheet", "crew timesheets and payroll", _TIMESHEET_COMMANDS)
    add_group(sub, "leave", "crew leave records", _LEAVE_COMMANDS)
    add_group(
        sub, "availability", "partial-day unavailability and calendars", _AVAILABILITY_COMMANDS
    )


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("timesheet", "crew-week"): lambda db, args, actor: create_crew_week(
        db,
        actor=actor(args),
        crew_id=args.crew_id,
        week_start=parse_date(args.week_start, field="week start"),
    ),
    ("timesheet", "create"): lambda db, args, actor: create_timesheet(
        db,
        actor=actor(args),
        member_id=args.member_id,
        week_start=parse_date(args.week_start, field="week start"),
    ),
    ("timesheet", "add-entry"): lambda db, args, actor: add_entry(
        db,
        actor=actor(args),
        timesheet_id=args.timesheet_id,
        entry_date=parse_date(args.date, field="entry date"),
        minutes=args.minutes,
        kind=args.kind,
        job_id=args.job_id,
        notes=args.notes,
    ),
    ("timesheet", "remove-entry"): lambda db, args, actor: remove_entry(
        db, actor=actor(args), timesheet_id=args.timesheet_id, entry_id=args.entry_id
    ),
    ("timesheet", "submit"): lambda db, args, actor: submit_timesheet(
        db, actor=actor(args), timesheet_id=args.timesheet_id
    ),
    ("timesheet", "approve"): lambda db, args, actor: approve_timesheet(
        db, actor=actor(args), timesheet_id=args.timesheet_id
    ),
    ("timesheet", "reject"): lambda db, args, actor: reject_timesheet(
        db, actor=actor(args), timesheet_id=args.timesheet_id, reason=args.reason
    ),
    ("timesheet", "pay"): lambda db, args, actor: mark_timesheet_paid(
        db, actor=actor(args), timesheet_id=args.timesheet_id
    ),
    ("timesheet", "show"): lambda db, args, actor: get_timesheet(db, args.timesheet_id),
    ("timesheet", "list"): lambda db, args, actor: list_timesheets(
        db,
        member_id=args.member_id,
        week_start=optional_date(args.week_start, "week start"),
        status=args.status,
    ),
    ("timesheet", "payroll"): lambda db, args, actor: payroll_export(
        db,
        actor=actor(args),
        week_start=parse_date(args.week_start, field="week start"),
        out_path=args.out,
        overwrite=args.overwrite,
    ),
    ("leave", "request"): lambda db, args, actor: request_leave(
        db,
        actor=actor(args),
        member_id=args.member_id,
        kind=args.kind,
        starts_on=parse_date(args.starts_on, field="leave start"),
        ends_on=parse_date(args.ends_on, field="leave end"),
        reason=args.reason,
    ),
    ("leave", "approve"): lambda db, args, actor: decide_leave(
        db, actor=actor(args), leave_id=args.leave_id, approve=True, reason=args.reason
    ),
    ("leave", "reject"): lambda db, args, actor: decide_leave(
        db, actor=actor(args), leave_id=args.leave_id, approve=False, reason=args.reason
    ),
    ("leave", "cancel"): lambda db, args, actor: cancel_leave(
        db, actor=actor(args), leave_id=args.leave_id, reason=args.reason
    ),
    ("leave", "list"): lambda db, args, actor: list_leave(
        db,
        member_id=args.member_id,
        status=args.status,
        date_from=optional_date(args.date_from, "from date"),
        date_to=optional_date(args.date_to, "to date"),
    ),
    ("availability", "add"): lambda db, args, actor: add_exception(
        db,
        actor=actor(args),
        member_id=args.member_id,
        exception_date=parse_date(args.date, field="exception date"),
        reason=args.reason,
        start_time=args.start,
        end_time=args.end,
    ),
    ("availability", "remove"): lambda db, args, actor: remove_exception(
        db, actor=actor(args), exception_id=args.exception_id
    ),
    ("availability", "list"): lambda db, args, actor: list_exceptions(
        db,
        member_id=args.member_id,
        date_from=optional_date(args.date_from, "from date"),
    ),
    ("availability", "calendar"): lambda db, args, actor: availability_calendar(
        db,
        crew_id=args.crew_id,
        week_start=parse_date(args.week_start, field="week start"),
    ),
    ("report", "labour-cost"): lambda db, args, actor: labour_cost_report(
        db,
        group_by=args.group_by,
        date_from=optional_date(args.date_from, "from date"),
        date_to=optional_date(args.date_to, "to date"),
    ),
    ("report", "hire-margin"): lambda db, args, actor: hire_labour_margin_report(db),
    ("report", "design-variance"): lambda db, args, actor: design_variance_report(
        db, hire_id=args.hire_id
    ),
    ("report", "leave-balance"): lambda db, args, actor: leave_balance_report(db, year=args.year),
}

dispatch = make_dispatch(_HANDLERS)
