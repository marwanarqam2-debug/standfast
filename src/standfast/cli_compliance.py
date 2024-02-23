"""CLI commands for the compliance calendar."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.compliance import (
    OBLIGATION_KINDS,
    OBLIGATION_STATUSES,
    cancel_obligation,
    complete_obligation,
    create_obligation,
    get_obligation,
    list_obligations,
)
from standfast.compliance_derived import sync_derived_obligations
from standfast.compliance_reports import (
    compliance_by_kind,
    compliance_by_owner,
    compliance_calendar,
    compliance_months,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a manual compliance obligation",
        (
            ("--kind", {"required": True, "choices": list(OBLIGATION_KINDS)}),
            text_arg("--title", required=True),
            text_arg("--owner", required=True),
            ("--due-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            int_arg("--recurrence-months"),
            int_arg("--warning-days", default=30),
            ("--notes", {}),
            as_of_arg(),
        ),
    ),
    (
        "list",
        "list compliance obligations by due date",
        (
            ("--kind", {"choices": list(OBLIGATION_KINDS)}),
            ("--owner", {}),
            ("--status", {"choices": list(OBLIGATION_STATUSES)}),
            ("--due-before", {"help": "ISO date YYYY-MM-DD"}),
            as_of_arg(),
        ),
    ),
    ("show", "show one compliance obligation", (id_arg("obligation_id"), as_of_arg())),
    (
        "complete",
        "complete an obligation (spawns the next if it recurs)",
        (id_arg("obligation_id"), ("--notes", {}), as_of_arg()),
    ),
    (
        "cancel",
        "cancel an open obligation with a reason",
        (id_arg("obligation_id"), reason_arg(), as_of_arg()),
    ),
    (
        "sync",
        "sync derived obligations from current expiries",
        (("--owner", {"default": "ops", "help": "owner for newly derived obligations"}),),
    ),
    ("calendar", "overdue / due-soon / later calendar", (as_of_arg(),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("compliance-calendar", "overdue / due-soon / later obligations", (as_of_arg(),)),
    ("compliance-owners", "open obligations per owner, worst first", (as_of_arg(),)),
    ("compliance-kinds", "open obligations per kind", (as_of_arg(),)),
    (
        "compliance-months",
        "obligations due per month",
        (as_of_arg(), int_arg("--months", default=6)),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "compliance", "compliance calendar obligations", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("compliance", "add"): bind(create_obligation, dates=("as_of",), required_dates=("due_on",)),
    ("compliance", "list"): bind(list_obligations, dates=("due_before", "as_of")),
    ("compliance", "show"): bind(get_obligation, dates=("as_of",)),
    ("compliance", "complete"): bind(complete_obligation, dates=("as_of",)),
    ("compliance", "cancel"): bind(cancel_obligation, dates=("as_of",)),
    ("compliance", "sync"): bind(sync_derived_obligations),
    ("compliance", "calendar"): bind(compliance_calendar, dates=("as_of",)),
    ("report", "compliance-calendar"): bind(compliance_calendar, dates=("as_of",)),
    ("report", "compliance-owners"): bind(compliance_by_owner, dates=("as_of",)),
    ("report", "compliance-kinds"): bind(compliance_by_kind, dates=("as_of",)),
    ("report", "compliance-months"): bind(compliance_months, dates=("as_of",)),
}

dispatch = make_dispatch(_HANDLERS)
