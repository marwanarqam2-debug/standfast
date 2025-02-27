"""CLI commands for incidents, corrective actions and safety reports."""

from __future__ import annotations

import argparse
from datetime import date
from typing import Any

from standfast.analytics.safety import incident_rate_report
from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    optional_date,
    reason_arg,
    text_arg,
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

_SEVERITY: tuple[str, dict[str, Any]] = ("--severity", {"choices": list(INCIDENT_SEVERITIES)})
_AS_OF: tuple[str, dict[str, Any]] = as_of_arg()
_LINKS = (
    int_arg("--hire-id"),
    int_arg("--site-id"),
    int_arg("--job-id"),
)

_INCIDENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record an incident",
        (
            ("--occurred-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--severity", {"required": True, "choices": list(INCIDENT_SEVERITIES)}),
            text_arg("--description", required=True),
            text_arg("--reported-by", required=True),
            ("--reported-on", {"help": "ISO date (default: today)"}),
            *_LINKS,
            int_arg("--injured-member-id"),
            ("--injured-name", {}),
            ("--lost-time", {"action": "store_true"}),
            int_arg("--lost-days", default=0),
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
    ("show", "show one incident with its actions", (id_arg("incident_id"),)),
    (
        "status",
        "move an incident's status",
        (
            id_arg("incident_id"),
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
            int_arg("--incident-id", required=True),
            text_arg("--description", required=True),
            text_arg("--owner", required=True),
            ("--due-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
        ),
    ),
    (
        "list",
        "list actions with overdue flags",
        (
            int_arg("--incident-id"),
            ("--owner", {}),
            ("--status", {"choices": ["open", "done", "cancelled"]}),
            _AS_OF,
        ),
    ),
    (
        "complete",
        "complete an action",
        (
            id_arg("action_id"),
            ("--date", {"help": "completion date (default: today)"}),
            ("--note", {}),
        ),
    ),
    (
        "cancel",
        "cancel an action with a reason",
        (id_arg("action_id"), reason_arg()),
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


def _incident_rate(db: Database, args: argparse.Namespace) -> Any:
    today = date.today()
    return incident_rate_report(
        db,
        date_from=optional_date(args.date_from, "from date") or date(today.year, 1, 1),
        date_to=optional_date(args.date_to, "to date") or today,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("incident", "record"): bind(
        record_incident,
        required_dates=("occurred_on",),
        dates=("reported_on",),
    ),
    ("incident", "list"): bind(list_incidents, dates=("date_from", "date_to")),
    ("incident", "show"): bind(get_incident),
    ("incident", "status"): bind(
        set_incident_status, dates=("closed_on",), rename={"closed_on": "date"}
    ),
    ("corrective-action", "add"): bind(add_corrective_action, required_dates=("due_on",)),
    ("corrective-action", "list"): bind(list_corrective_actions, dates=("as_of",)),
    ("corrective-action", "complete"): bind(
        complete_corrective_action,
        dates=("completed_on",),
        rename={"completed_on": "date", "completion_note": "note"},
    ),
    ("corrective-action", "cancel"): bind(cancel_corrective_action),
    ("corrective-action", "overdue"): bind(overdue_corrective_actions, dates=("as_of",)),
    ("report", "incident-rate"): lambda db, args, actor: _incident_rate(db, args),
    ("report", "overdue-actions"): bind(overdue_corrective_actions, dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("incident", "incidents and near misses", _INCIDENT_COMMANDS),
        ("corrective-action", "corrective actions from incidents", _ACTION_COMMANDS),
    ),
    reports=_REPORT_COMMANDS,
    handlers=_HANDLERS,
)
