"""CLI commands for internal quality audits."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.quality_audit_findings import (
    add_action,
    add_finding,
    cancel_action,
    close_finding,
    complete_action,
    list_findings,
    overdue_actions,
    verify_action,
)
from standfast.quality_audit_reports import audit_summary, audit_trend
from standfast.quality_audits import (
    AUDIT_STATUSES,
    SCOPE_KINDS,
    SEVERITIES,
    cancel_audit,
    close_audit,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "schedule",
        "schedule an audit against a yard, site, customer or process",
        (
            text_arg("--title", required=True),
            ("--scope-kind", {"choices": list(SCOPE_KINDS), "required": True}),
            int_arg("--yard-id"),
            int_arg("--site-id"),
            int_arg("--customer-id"),
            text_arg("--process-name"),
            text_arg("--auditor", required=True),
            ("--scheduled-on", {"required": True, "help": "ISO date"}),
            ("--due-on", {"required": True, "help": "ISO date"}),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list quality audits",
        (
            ("--status", {"choices": list(AUDIT_STATUSES)}),
            ("--scope-kind", {"choices": list(SCOPE_KINDS)}),
            text_arg("--auditor"),
        ),
    ),
    ("show", "show one audit with findings and actions", (id_arg("audit_id"),)),
    (
        "start",
        "start a scheduled audit",
        (id_arg("audit_id"), ("--started-on", {"required": True, "help": "ISO date"})),
    ),
    (
        "finding-add",
        "raise a finding on an in-progress audit",
        (
            id_arg("audit_id"),
            text_arg("--category", required=True),
            ("--severity", {"choices": list(SEVERITIES), "required": True}),
            text_arg("--description", required=True),
            text_arg("--requirement-ref"),
            int_arg("--incident-id"),
            int_arg("--defect-id"),
        ),
    ),
    (
        "findings",
        "list audit findings",
        (
            int_arg("--audit-id"),
            ("--status", {"choices": ["open", "actioned", "closed", "accepted"]}),
            ("--severity", {"choices": list(SEVERITIES)}),
        ),
    ),
    (
        "action-add",
        "assign a corrective action to a finding",
        (
            id_arg("finding_id"),
            text_arg("--description", required=True),
            text_arg("--owner", required=True),
            ("--due-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    (
        "action-complete",
        "complete a corrective action",
        (
            id_arg("action_id"),
            ("--completed-on", {"required": True, "help": "ISO date"}),
            text_arg("--completion-note", required=True),
        ),
    ),
    (
        "action-verify",
        "verify a completed action (not the completer)",
        (
            id_arg("action_id"),
            ("--verified-on", {"required": True, "help": "ISO date"}),
            text_arg("--verification-note", required=True),
        ),
    ),
    (
        "action-cancel",
        "cancel a corrective action with a reason",
        (id_arg("action_id"), reason_arg()),
    ),
    (
        "finding-close",
        "close a finding once its actions are verified",
        (
            id_arg("finding_id"),
            ("--closed-on", {"required": True, "help": "ISO date"}),
            text_arg("--closure-evidence", required=True),
            ("--accepted", {"action": "store_true", "help": "accept instead of close"}),
        ),
    ),
    (
        "complete",
        "complete the fieldwork of an in-progress audit",
        (id_arg("audit_id"), ("--completed-on", {"required": True, "help": "ISO date"})),
    ),
    (
        "close",
        "close a completed audit (not the completer)",
        (
            id_arg("audit_id"),
            ("--closed-on", {"required": True, "help": "ISO date"}),
            text_arg("--closure-notes"),
        ),
    ),
    ("cancel", "cancel a live audit with a reason", (id_arg("audit_id"), reason_arg())),
    ("overdue-actions", "corrective actions past their due date", (as_of_arg(),)),
    ("summary", "audit position and closure rates", (as_of_arg(),)),
    (
        "trend",
        "findings by month, severity and category",
        (
            ("--from", {"dest": "date_from", "required": True, "help": "ISO date"}),
            ("--to", {"dest": "date_to", "required": True, "help": "ISO date"}),
        ),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("quality-audit", "schedule"): bind(schedule_audit, required_dates=("scheduled_on", "due_on")),
    ("quality-audit", "list"): bind(list_audits),
    ("quality-audit", "show"): bind(get_audit),
    ("quality-audit", "start"): bind(start_audit, required_dates=("started_on",)),
    ("quality-audit", "finding-add"): bind(add_finding),
    ("quality-audit", "findings"): bind(list_findings),
    ("quality-audit", "action-add"): bind(add_action, required_dates=("due_on",)),
    ("quality-audit", "action-complete"): bind(complete_action, required_dates=("completed_on",)),
    ("quality-audit", "action-verify"): bind(verify_action, required_dates=("verified_on",)),
    ("quality-audit", "action-cancel"): bind(cancel_action),
    ("quality-audit", "finding-close"): bind(close_finding, required_dates=("closed_on",)),
    ("quality-audit", "complete"): bind(complete_audit, required_dates=("completed_on",)),
    ("quality-audit", "close"): bind(close_audit, required_dates=("closed_on",)),
    ("quality-audit", "cancel"): bind(cancel_audit),
    ("quality-audit", "overdue-actions"): bind(overdue_actions, today_dates=("as_of",)),
    ("quality-audit", "summary"): bind(audit_summary, today_dates=("as_of",)),
    ("quality-audit", "trend"): bind(audit_trend, required_dates=("date_from", "date_to")),
    ("report", "quality-audits"): bind(audit_summary, today_dates=("as_of",)),
    ("report", "quality-audit-trend"): bind(
        audit_trend,
        year_start_dates=("date_from",),
        today_dates=("date_to",),
        rename={"date_from": "from_date", "date_to": "to_date"},
    ),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("quality-audits", "quality audit position and closure rates", (as_of_arg(),)),
    (
        "quality-audit-trend",
        "audit findings by month and category",
        (
            ("--from", {"dest": "from_date", "help": "ISO date (default: 1 Jan)"}),
            ("--to", {"dest": "to_date", "help": "ISO date (default: today)"}),
        ),
    ),
)

register, register_reports, dispatch = cli_module(
    groups=(("quality-audit", "internal quality audits", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
