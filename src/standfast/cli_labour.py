"""CLI commands for timesheets, leave and availability."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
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

_TIMESHEET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "open a member's week (Monday start)",
        (
            int_arg("--member-id", required=True),
            ("--week-start", {"required": True, "help": "Monday, ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "add-entry",
        "record minutes (overtime auto-split)",
        (
            id_arg("timesheet_id"),
            ("--date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--minutes", required=True),
            (
                "--kind",
                {
                    "default": "standard",
                    "choices": ["standard", "overtime", "travel", "training", "sick", "holiday"],
                },
            ),
            int_arg("--job-id"),
            ("--notes", {}),
        ),
    ),
    (
        "remove-entry",
        "delete an entry from a draft sheet",
        (id_arg("timesheet_id"), id_arg("entry_id")),
    ),
    ("submit", "submit for approval", (id_arg("timesheet_id"),)),
    ("approve", "approve (not the submitter)", (id_arg("timesheet_id"),)),
    ("pay", "mark paid after payroll ran", (id_arg("timesheet_id"),)),
    ("show", "show one timesheet with entries", (id_arg("timesheet_id"),)),
    (
        "reject",
        "reject with a reason (not the submitter)",
        (id_arg("timesheet_id"), reason_arg()),
    ),
    (
        "list",
        "list timesheets",
        (
            int_arg("--member-id"),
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
            int_arg("--member-id", required=True),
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
        (id_arg("leave_id"), ("--reason", {})),
    ),
    (
        "cancel",
        "cancel a pending or approved record",
        (id_arg("leave_id"), reason_arg()),
    ),
    (
        "reject",
        "reject with a reason",
        (id_arg("leave_id"), reason_arg()),
    ),
    (
        "list",
        "list leave records",
        (
            int_arg("--member-id"),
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
            int_arg("--member-id", required=True),
            ("--date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            reason_arg(),
            ("--start", {"help": "HH:MM; omit both times for all day"}),
            ("--end", {"help": "HH:MM"}),
        ),
    ),
    ("remove", "remove an exception", (id_arg("exception_id"),)),
    (
        "list",
        "list exceptions",
        (
            int_arg("--member-id"),
            ("--from", {"dest": "date_from", "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "calendar",
        "one crew's week",
        (
            int_arg("--crew-id", required=True),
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
    ("design-variance", "actual crew minutes vs design estimate", (int_arg("--hire-id"),)),
    ("hire-margin", "invoiced revenue vs labour cost per hire", ()),
    (
        "leave-balance",
        "approved leave days by member/kind",
        (int_arg("--year", required=True),),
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
    ("timesheet", "crew-week"): bind(create_crew_week, required_dates=("week_start",)),
    ("timesheet", "create"): bind(create_timesheet, required_dates=("week_start",)),
    ("timesheet", "add-entry"): bind(
        add_entry, required_dates=("entry_date",), rename={"entry_date": "date"}
    ),
    ("timesheet", "remove-entry"): bind(remove_entry),
    ("timesheet", "submit"): bind(submit_timesheet),
    ("timesheet", "approve"): bind(approve_timesheet),
    ("timesheet", "reject"): bind(reject_timesheet),
    ("timesheet", "pay"): bind(mark_timesheet_paid),
    ("timesheet", "show"): bind(get_timesheet),
    ("timesheet", "list"): bind(list_timesheets, dates=("week_start",)),
    ("timesheet", "payroll"): bind(
        payroll_export, required_dates=("week_start",), rename={"out_path": "out"}
    ),
    ("leave", "request"): bind(request_leave, required_dates=("starts_on", "ends_on")),
    ("leave", "approve"): bind(decide_leave, consts={"approve": True}),
    ("leave", "reject"): bind(decide_leave, consts={"approve": False}),
    ("leave", "cancel"): bind(cancel_leave),
    ("leave", "list"): bind(list_leave, dates=("date_from", "date_to")),
    ("availability", "add"): bind(
        add_exception,
        required_dates=("exception_date",),
        rename={"exception_date": "date", "start_time": "start", "end_time": "end"},
    ),
    ("availability", "remove"): bind(remove_exception),
    ("availability", "list"): bind(list_exceptions, dates=("date_from",)),
    ("availability", "calendar"): bind(availability_calendar, required_dates=("week_start",)),
    ("report", "labour-cost"): bind(labour_cost_report, dates=("date_from", "date_to")),
    ("report", "hire-margin"): bind(hire_labour_margin_report),
    ("report", "design-variance"): bind(design_variance_report),
    ("report", "leave-balance"): bind(leave_balance_report),
}

dispatch = make_dispatch(_HANDLERS)
