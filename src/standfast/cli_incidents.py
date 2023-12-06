"""CLI commands for incidents, corrective actions and safety reports."""

from __future__ import annotations

import argparse
from datetime import date
from typing import Any

from standfast.analytics.safety import incident_rate_report
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
from standfast.incidents import (
    INCIDENT_SEVERITIES,
    add_corrective_action,
    cancel_corrective_action,
    complete_corrective_action,
    get_incident,
    list_corrective_actions,
    list_incidents,
    overdue_corrective_actions,
    record_incident,
    set_incident_status,
)
from standfast.store import Database
from standfast.validate import parse_date

_SEVERITY: tuple[str, dict[str, Any]] = ("--severity", {"choices": list(INCIDENT_SEVERITIES)})
_AS_OF: tuple[str, dict[str, Any]] = ("--as-of", {"help": "ISO date (default: today)"})
_LINKS = (
    ("--hire-id", {"type": int}),
    ("--site-id", {"type": int}),
    ("--job-id", {"type": int}),
)

_INCIDENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record an incident",
        (
            ("--occurred-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--severity", {"required": True, "choices": list(INCIDENT_SEVERITIES)}),
            ("--description", {"required": True}),
            ("--reported-by", {"required": True}),
            ("--reported-on", {"help": "ISO date (default: today)"}),
            *_LINKS,
            ("--injured-member-id", {"type": int}),
            ("--injured-name", {}),
            ("--lost-time", {"action": "store_true"}),
            ("--lost-days", {"type": int, "default": 0}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list incidents",
        (
            _SEVERITY,
            ("--status", {"choices": ["open", "investigating", "closed"]}),
            *_LINKS,
            ("--from", {"dest": "date_from", "help": "ISO date"}),
            ("--to", {"dest": "date_to", "help": "ISO date"}),
        ),
    ),
    ("show", "show one incident with its actions", (("incident_id", {"type": int}),)),
    (
        "status",
        "move an incident's status",
        (
            ("incident_id", {"type": int}),
            ("status", {"choices": ["investigating", "closed"]}),
            ("--root-cause", {"help": "required when closing"}),
            ("--date", {"help": "closure date (default: today)"}),
        ),
    ),
)

_ACTION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add an action to an incident",
        (
            ("--incident-id", {"type": int, "required": True}),
            ("--description", {"required": True}),
            ("--owner", {"required": True}),
            ("--due-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
        ),
    ),
    (
        "list",
        "list actions with overdue flags",
        (
            ("--incident-id", {"type": int}),
            ("--owner", {}),
            ("--status", {"choices": ["open", "done", "cancelled"]}),
            _AS_OF,
        ),
    ),
    (
        "complete",
        "complete an action",
        (
            ("action_id", {"type": int}),
            ("--date", {"help": "completion date (default: today)"}),
            ("--note", {}),
        ),
    ),
    (
        "cancel",
        "cancel an action with a reason",
        (("action_id", {"type": int}), ("--reason", {"required": True})),
    ),
    ("overdue", "open actions past their due date", (_AS_OF,)),
)

_REPORT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "incident-rate",
        "incident counts and rates per 100k crew-hours",
        (
            ("--from", {"dest": "date_from", "help": "ISO date (default: 1 Jan)"}),
            ("--to", {"dest": "date_to", "help": "ISO date (default: today)"}),
        ),
    ),
    ("overdue-actions", "corrective actions past their due date", (_AS_OF,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "incident", "incidents and near misses", _INCIDENT_COMMANDS)
    add_group(sub, "corrective-action", "corrective actions from incidents", _ACTION_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORT_COMMANDS)


def _incident_rate(db: Database, args: argparse.Namespace) -> Any:
    today = date.today()
    return incident_rate_report(
        db,
        date_from=optional_date(args.date_from, "from date") or date(today.year, 1, 1),
        date_to=optional_date(args.date_to, "to date") or today,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("incident", "record"): lambda db, args, actor: record_incident(
        db,
        actor=actor(args),
        occurred_on=parse_date(args.occurred_on, field="occurred date"),
        severity=args.severity,
        description=args.description,
        reported_by=args.reported_by,
        reported_on=optional_date(args.reported_on, "reported date"),
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        injured_member_id=args.injured_member_id,
        injured_name=args.injured_name,
        lost_time=args.lost_time,
        lost_days=args.lost_days,
        notes=args.notes,
    ),
    ("incident", "list"): lambda db, args, actor: list_incidents(
        db,
        severity=args.severity,
        status=args.status,
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        date_from=optional_date(args.date_from, "from date"),
        date_to=optional_date(args.date_to, "to date"),
    ),
    ("incident", "show"): lambda db, args, actor: get_incident(db, args.incident_id),
    ("incident", "status"): lambda db, args, actor: set_incident_status(
        db,
        actor=actor(args),
        incident_id=args.incident_id,
        status=args.status,
        root_cause=args.root_cause,
        closed_on=optional_date(args.date, "closure date"),
    ),
    ("corrective-action", "add"): lambda db, args, actor: add_corrective_action(
        db,
        actor=actor(args),
        incident_id=args.incident_id,
        description=args.description,
        owner=args.owner,
        due_on=parse_date(args.due_on, field="due date"),
    ),
    ("corrective-action", "list"): lambda db, args, actor: list_corrective_actions(
        db,
        incident_id=args.incident_id,
        owner=args.owner,
        status=args.status,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("corrective-action", "complete"): lambda db, args, actor: complete_corrective_action(
        db,
        actor=actor(args),
        action_id=args.action_id,
        completed_on=optional_date(args.date, "completion date"),
        completion_note=args.note,
    ),
    ("corrective-action", "cancel"): lambda db, args, actor: cancel_corrective_action(
        db, actor=actor(args), action_id=args.action_id, reason=args.reason
    ),
    ("corrective-action", "overdue"): lambda db, args, actor: overdue_corrective_actions(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("report", "incident-rate"): lambda db, args, actor: _incident_rate(db, args),
    ("report", "overdue-actions"): lambda db, args, actor: overdue_corrective_actions(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
}


dispatch = make_dispatch(_HANDLERS)
