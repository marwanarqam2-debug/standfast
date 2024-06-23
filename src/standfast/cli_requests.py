"""CLI commands for customer service requests."""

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
from standfast.jobs import JOB_KINDS
from standfast.request_reports import ageing_report, ageing_summary, sla_report
from standfast.requests import (
    REQUEST_KINDS,
    REQUEST_PRIORITIES,
    REQUEST_STATUSES,
    cancel_request,
    complete_request,
    convert_request,
    create_request,
    get_request,
    list_requests,
    reject_request,
    triage_request,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "record a customer service request",
        (
            int_arg("--customer-id", required=True),
            ("--kind", {"choices": list(REQUEST_KINDS), "required": True}),
            text_arg("--title", required=True),
            int_arg("--hire-id"),
            int_arg("--site-id"),
            ("--priority", {"choices": list(REQUEST_PRIORITIES), "default": "normal"}),
            ("--description", {}),
            ("--requested-on", _DATE),
            ("--requested-by", {}),
            int_arg("--sla-days"),
            ("--extend-to-date", _DATE),
        ),
    ),
    (
        "list",
        "list service requests",
        (
            ("--status", {"choices": list(REQUEST_STATUSES)}),
            ("--kind", {"choices": list(REQUEST_KINDS)}),
            int_arg("--customer-id"),
            as_of_arg(),
        ),
    ),
    ("show", "show one service request", (id_arg("request_id"), as_of_arg())),
    ("triage", "triage a new request", (id_arg("request_id"),)),
    (
        "convert",
        "convert a request to a job or hire extension",
        (
            id_arg("request_id"),
            ("--scheduled-date", _DATE),
            ("--start-time", {"default": "08:00"}),
            ("--end-time", {"default": "10:00"}),
            int_arg("--crew-id"),
            int_arg("--vehicle-id"),
            ("--job-kind", {"choices": list(JOB_KINDS)}),
        ),
    ),
    (
        "complete",
        "complete a request",
        (
            id_arg("request_id"),
            ("--completed-on", _DATE),
            ("--outcome-notes", {}),
        ),
    ),
    ("cancel", "cancel a request", (id_arg("request_id"), reason_arg())),
    ("reject", "reject a request", (id_arg("request_id"), reason_arg())),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("request-ageing", "open service requests by SLA due date", (as_of_arg(),)),
    ("request-ageing-summary", "open requests per ageing bucket", (as_of_arg(),)),
    (
        "request-sla",
        "SLA attainment per request kind",
        (
            ("--period-start", {"required": True, **_DATE}),
            ("--period-end", {"required": True, **_DATE}),
            as_of_arg(),
        ),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("request", "add"): bind(create_request, dates=("requested_on", "extend_to_date")),
    ("request", "list"): bind(list_requests, dates=("as_of",)),
    ("request", "show"): bind(get_request, dates=("as_of",)),
    ("request", "triage"): bind(triage_request),
    ("request", "convert"): bind(convert_request, dates=("scheduled_date",)),
    ("request", "complete"): bind(complete_request, dates=("completed_on",)),
    ("request", "cancel"): bind(cancel_request),
    ("request", "reject"): bind(reject_request),
    ("report", "request-ageing"): bind(ageing_report, dates=("as_of",)),
    ("report", "request-ageing-summary"): bind(ageing_summary, dates=("as_of",)),
    ("report", "request-sla"): bind(
        sla_report, required_dates=("period_start", "period_end"), dates=("as_of",)
    ),
}

register, register_reports, dispatch = cli_module(
    groups=(("request", "customer service requests", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
