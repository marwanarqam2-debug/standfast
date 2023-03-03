"""CLI commands for incidents, corrective actions and safety reports."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.analytics.safety import incident_rate_report
from standfast.cli_args import Handler, dispatch_table, optional_date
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


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    incident = sub.add_parser("incident", help="incidents and near misses").add_subparsers(
        dest="subcommand", required=True
    )
    record = incident.add_parser("record", help="record an incident")
    record.add_argument("--occurred-on", required=True, help="ISO date YYYY-MM-DD")
    record.add_argument("--severity", required=True, choices=list(INCIDENT_SEVERITIES))
    record.add_argument("--description", required=True)
    record.add_argument("--reported-by", required=True)
    record.add_argument("--reported-on", help="ISO date (default: today)")
    record.add_argument("--hire-id", type=int)
    record.add_argument("--site-id", type=int)
    record.add_argument("--job-id", type=int)
    record.add_argument("--injured-member-id", type=int)
    record.add_argument("--injured-name")
    record.add_argument("--lost-time", action="store_true")
    record.add_argument("--lost-days", type=int, default=0)
    record.add_argument("--notes")
    listing = incident.add_parser("list", help="list incidents")
    listing.add_argument("--severity", choices=list(INCIDENT_SEVERITIES))
    listing.add_argument("--status", choices=["open", "investigating", "closed"])
    listing.add_argument("--hire-id", type=int)
    listing.add_argument("--site-id", type=int)
    listing.add_argument("--job-id", type=int)
    listing.add_argument("--from", dest="date_from", help="ISO date")
    listing.add_argument("--to", dest="date_to", help="ISO date")
    show = incident.add_parser("show", help="show one incident with its actions")
    show.add_argument("incident_id", type=int)
    status = incident.add_parser("status", help="move an incident's status")
    status.add_argument("incident_id", type=int)
    status.add_argument("status", choices=["investigating", "closed"])
    status.add_argument("--root-cause", help="required when closing")
    status.add_argument("--date", help="closure date (default: today)")

    action = sub.add_parser(
        "corrective-action", help="corrective actions from incidents"
    ).add_subparsers(dest="subcommand", required=True)
    add = action.add_parser("add", help="add an action to an incident")
    add.add_argument("--incident-id", type=int, required=True)
    add.add_argument("--description", required=True)
    add.add_argument("--owner", required=True)
    add.add_argument("--due-on", required=True, help="ISO date YYYY-MM-DD")
    listing = action.add_parser("list", help="list actions with overdue flags")
    listing.add_argument("--incident-id", type=int)
    listing.add_argument("--owner")
    listing.add_argument("--status", choices=["open", "done", "cancelled"])
    listing.add_argument("--as-of", help="ISO date (default: today)")
    complete = action.add_parser("complete", help="complete an action")
    complete.add_argument("action_id", type=int)
    complete.add_argument("--date", help="completion date (default: today)")
    complete.add_argument("--note")
    cancel = action.add_parser("cancel", help="cancel an action with a reason")
    cancel.add_argument("action_id", type=int)
    cancel.add_argument("--reason", required=True)
    overdue = action.add_parser("overdue", help="open actions past their due date")
    overdue.add_argument("--as-of", help="ISO date (default: today)")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    rate = report.add_parser("incident-rate", help="incident counts and rates per 100k crew-hours")
    rate.add_argument("--from", dest="date_from", help="ISO date (default: 1 Jan)")
    rate.add_argument("--to", dest="date_to", help="ISO date (default: today)")
    overdue = report.add_parser("overdue-actions", help="corrective actions past their due date")
    overdue.add_argument("--as-of", help="ISO date (default: today)")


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


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    return dispatch_table(_HANDLERS, db, args, actor)
