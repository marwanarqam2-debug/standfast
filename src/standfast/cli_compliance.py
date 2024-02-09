"""CLI commands for the compliance calendar."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    id_arg,
    int_arg,
    make_dispatch,
    optional_date,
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
from standfast.validate import parse_date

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
    ("compliance", "add"): lambda db, args, actor: create_obligation(
        db,
        actor=actor(args),
        kind=args.kind,
        title=args.title,
        owner=args.owner,
        due_on=parse_date(args.due_on, field="due date"),
        recurrence_months=args.recurrence_months,
        warning_days=args.warning_days,
        notes=args.notes,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("compliance", "list"): lambda db, args, actor: list_obligations(
        db,
        kind=args.kind,
        owner=args.owner,
        status=args.status,
        due_before=optional_date(args.due_before, "due-before date"),
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("compliance", "show"): lambda db, args, actor: get_obligation(
        db, args.obligation_id, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("compliance", "complete"): lambda db, args, actor: complete_obligation(
        db,
        actor=actor(args),
        obligation_id=args.obligation_id,
        notes=args.notes,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("compliance", "cancel"): lambda db, args, actor: cancel_obligation(
        db,
        actor=actor(args),
        obligation_id=args.obligation_id,
        reason=args.reason,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("compliance", "sync"): lambda db, args, actor: sync_derived_obligations(
        db, actor=actor(args), owner=args.owner
    ),
    ("compliance", "calendar"): lambda db, args, actor: compliance_calendar(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("report", "compliance-calendar"): lambda db, args, actor: compliance_calendar(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("report", "compliance-owners"): lambda db, args, actor: compliance_by_owner(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("report", "compliance-kinds"): lambda db, args, actor: compliance_by_kind(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("report", "compliance-months"): lambda db, args, actor: compliance_months(
        db, as_of=optional_date(args.as_of, "as-of date"), months=args.months
    ),
}

dispatch = make_dispatch(_HANDLERS)
