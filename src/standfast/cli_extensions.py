"""CLI commands for hire extension requests."""

from __future__ import annotations

from standfast.cli_args import (
    DATE_KWARGS,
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
from standfast.extension_reports import extension_ageing, extension_summary
from standfast.extensions import (
    REQUEST_STATES,
    REQUEST_STATUSES,
    apply_extension_request,
    approve_extension_request,
    create_extension_request,
    get_extension_request,
    list_extension_requests,
    reject_extension_request,
    withdraw_extension_request,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "record a customer hire extension request",
        (
            int_arg("--hire-id", required=True),
            text_arg("--requested-by", required=True),
            ("--requested-on", DATE_KWARGS),
            ("--requested-end", {"required": True, **DATE_KWARGS}),
            ("--expires-on", DATE_KWARGS),
            reason_arg(),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list hire extension requests",
        (
            ("--status", {"choices": list(REQUEST_STATUSES)}),
            ("--state", {"choices": list(REQUEST_STATES)}),
            int_arg("--hire-id"),
            int_arg("--customer-id"),
            as_of_arg(),
        ),
    ),
    ("show", "show one hire extension request", (id_arg("request_id"), as_of_arg())),
    (
        "approve",
        "approve a pending extension request (segregated)",
        (id_arg("request_id"), ("--decided-on", DATE_KWARGS), ("--decision-reason", {})),
    ),
    (
        "reject",
        "reject a pending extension request (segregated)",
        (
            id_arg("request_id"),
            ("--decided-on", DATE_KWARGS),
            text_arg("--decision-reason", required=True),
        ),
    ),
    (
        "withdraw",
        "withdraw a pending extension request (recorder only)",
        (id_arg("request_id"), ("--withdrawn-on", DATE_KWARGS), reason_arg()),
    ),
    (
        "apply",
        "apply an approved extension request exactly once",
        (id_arg("request_id"), ("--applied-on", DATE_KWARGS)),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("extension-ageing", "pending hire extension requests oldest first", (as_of_arg(),)),
    ("extension-summary", "extension request counts and exact-cent value", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("hire-extension", "add"): bind(
        create_extension_request,
        required_dates=("requested_end",),
        today_dates=("requested_on",),
    ),
    ("hire-extension", "list"): bind(list_extension_requests, today_dates=("as_of",)),
    ("hire-extension", "show"): bind(get_extension_request, today_dates=("as_of",)),
    ("hire-extension", "approve"): bind(approve_extension_request, today_dates=("decided_on",)),
    ("hire-extension", "reject"): bind(reject_extension_request, today_dates=("decided_on",)),
    ("hire-extension", "withdraw"): bind(withdraw_extension_request, today_dates=("withdrawn_on",)),
    ("hire-extension", "apply"): bind(apply_extension_request, today_dates=("applied_on",)),
    ("report", "extension-ageing"): bind(extension_ageing, today_dates=("as_of",)),
    ("report", "extension-summary"): bind(extension_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("hire-extension", "customer hire extension requests", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
