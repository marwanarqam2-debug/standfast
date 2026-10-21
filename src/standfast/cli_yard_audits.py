"""CLI commands for yard safety audits."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.store import Database
from standfast.validate import parse_date
from standfast.yard_audit_reports import audit_summary, audit_trend, open_actions
from standfast.yard_audits import (
    AUDIT_STATUSES,
    OUTCOMES,
    SEVERITIES,
    add_item,
    answer_item,
    cancel_audit,
    complete_action,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
    verify_action,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "schedule",
        "schedule a yard safety audit (standard checklist by default)",
        (
            int_arg("--yard-id", required=True),
            text_arg("--auditor", required=True),
            ("--scheduled-on", REQUIRED_DATE_KWARGS),
            ("--no-standard-checklist", {"action": "store_true", "dest": "no_standard_checklist"}),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list yard safety audits",
        (int_arg("--yard-id"), ("--status", {"choices": list(AUDIT_STATUSES)})),
    ),
    ("show", "one yard audit with its checklist", (id_arg("audit_id"),)),
    (
        "start",
        "start a scheduled yard audit",
        (id_arg("audit_id"), ("--started-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "item-add",
        "add a checklist item to an audit",
        (
            id_arg("audit_id"),
            text_arg("--area", required=True),
            text_arg("--check-text", required=True),
            ("--severity", {"choices": list(SEVERITIES), "default": "minor"}),
        ),
    ),
    (
        "item-answer",
        "answer a checklist item (fail names the hazard)",
        (
            id_arg("item_id"),
            ("--outcome", {"required": True, "choices": list(OUTCOMES)}),
            text_arg("--hazard"),
            text_arg("--action-owner"),
            ("--action-due-on", {"help": "ISO date"}),
            text_arg("--notes"),
        ),
    ),
    (
        "action-complete",
        "complete a corrective action",
        (id_arg("item_id"), ("--completed-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "action-verify",
        "verify a completed action (segregated)",
        (id_arg("item_id"), ("--verified-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "complete",
        "complete the walk and freeze the score",
        (id_arg("audit_id"), ("--completed-on", REQUIRED_DATE_KWARGS)),
    ),
    ("cancel", "cancel a yard audit", (id_arg("audit_id"), text_arg("--reason", required=True))),
    ("actions", "open corrective actions, overdue flagged", (as_of_arg(),)),
    ("trend", "completed-audit score trend by yard", (int_arg("--yard-id"),)),
    ("summary", "yard audit headline position", (as_of_arg(),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("yard-audit-trend", "yard safety audit score trend", (int_arg("--yard-id"),)),
    ("yard-audit-actions", "open yard-audit corrective actions", (as_of_arg(),)),
)


def _schedule(db: Database, args: argparse.Namespace, actor: Callable[..., str]) -> object:
    return schedule_audit(
        db,
        actor=actor(args),
        yard_id=args.yard_id,
        auditor=args.auditor,
        scheduled_on=parse_date(args.scheduled_on, field="scheduled-on date"),
        empty_checklist=args.no_standard_checklist,
        notes=args.notes,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("yard-audit", "schedule"): _schedule,
    ("yard-audit", "list"): bind(list_audits),
    ("yard-audit", "show"): bind(get_audit),
    ("yard-audit", "start"): bind(start_audit, required_dates=("started_on",)),
    ("yard-audit", "item-add"): bind(add_item),
    ("yard-audit", "item-answer"): bind(answer_item),
    ("yard-audit", "action-complete"): bind(complete_action, required_dates=("completed_on",)),
    ("yard-audit", "action-verify"): bind(verify_action, required_dates=("verified_on",)),
    ("yard-audit", "complete"): bind(complete_audit, required_dates=("completed_on",)),
    ("yard-audit", "cancel"): bind(cancel_audit),
    ("yard-audit", "actions"): bind(open_actions, today_dates=("as_of",)),
    ("yard-audit", "trend"): bind(audit_trend),
    ("yard-audit", "summary"): bind(audit_summary, today_dates=("as_of",)),
    ("report", "yard-audit-trend"): bind(audit_trend),
    ("report", "yard-audit-actions"): bind(open_actions, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("yard-audit", "yard safety audits", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
