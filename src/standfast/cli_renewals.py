"""CLI commands for insurance renewal cases."""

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
from standfast.renewal_reports import (
    renewal_ageing,
    renewal_quote_comparison,
    renewal_summary,
)
from standfast.renewals import (
    CASE_STATUSES,
    accept_renewal_quote,
    add_renewal_quote,
    cancel_renewal_case,
    decline_renewal_case,
    expiring_without_case,
    get_renewal_case,
    lapse_renewal_case,
    list_renewal_cases,
    open_renewal_case,
)

_MONEY = {"help": "decimal amount"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "open",
        "open a renewal case against an expiring policy",
        (int_arg("--policy-id", required=True), ("--opened-on", DATE_KWARGS), ("--notes", {})),
    ),
    (
        "list",
        "list renewal cases",
        (("--status", {"choices": list(CASE_STATUSES)}), int_arg("--policy-id"), as_of_arg()),
    ),
    ("show", "show one renewal case with its quotes", (id_arg("case_id"), as_of_arg())),
    (
        "quote",
        "record a renewal quote exactly as offered",
        (
            id_arg("case_id"),
            text_arg("--insurer", required=True),
            text_arg("--policy-number", required=True),
            ("--cover-limit", {"required": True, **_MONEY}),
            ("--excess", {"default": "0", **_MONEY}),
            ("--premium", {"default": "0", **_MONEY}),
            ("--valid-from", {"required": True, **DATE_KWARGS}),
            ("--valid-to", {"required": True, **DATE_KWARGS}),
            ("--received-on", DATE_KWARGS),
            ("--notes", {}),
        ),
    ),
    (
        "compare",
        "quotes against the expiring policy, exact cents",
        (id_arg("case_id"), as_of_arg()),
    ),
    (
        "accept",
        "accept a quote, creating the successor policy (segregated)",
        (
            id_arg("case_id"),
            int_arg("--quote-id", required=True),
            ("--decided-on", DATE_KWARGS),
            ("--decision-reason", {}),
        ),
    ),
    (
        "decline",
        "decline to renew, by recorded choice",
        (id_arg("case_id"), reason_arg(), ("--decided-on", DATE_KWARGS)),
    ),
    (
        "lapse",
        "mark an open case lapsed after expiry",
        (id_arg("case_id"), reason_arg(), ("--decided-on", DATE_KWARGS)),
    ),
    (
        "cancel",
        "cancel a case opened in error",
        (id_arg("case_id"), reason_arg(), ("--decided-on", DATE_KWARGS)),
    ),
    (
        "expiring",
        "policies expiring soon with no open renewal case",
        (as_of_arg(), int_arg("--within-days", default=90)),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("renewal-ageing", "open renewal cases oldest due first", (as_of_arg(),)),
    ("renewal-summary", "renewal counts, warnings and premium movement", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("renewal", "open"): bind(open_renewal_case, today_dates=("opened_on",)),
    ("renewal", "list"): bind(list_renewal_cases, today_dates=("as_of",)),
    ("renewal", "show"): bind(get_renewal_case, today_dates=("as_of",)),
    ("renewal", "quote"): bind(
        add_renewal_quote,
        required_dates=("valid_from", "valid_to"),
        today_dates=("received_on",),
        rename={
            "cover_limit_cents": "cover_limit",
            "excess_cents": "excess",
            "premium_cents": "premium",
        },
    ),
    ("renewal", "compare"): bind(renewal_quote_comparison, today_dates=("as_of",)),
    ("renewal", "accept"): bind(accept_renewal_quote, today_dates=("decided_on",)),
    ("renewal", "decline"): bind(decline_renewal_case, today_dates=("decided_on",)),
    ("renewal", "lapse"): bind(lapse_renewal_case, today_dates=("decided_on",)),
    ("renewal", "cancel"): bind(cancel_renewal_case, today_dates=("decided_on",)),
    ("renewal", "expiring"): bind(expiring_without_case, today_dates=("as_of",)),
    ("report", "renewal-ageing"): bind(renewal_ageing, today_dates=("as_of",)),
    ("report", "renewal-summary"): bind(renewal_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("renewal", "insurance renewal cases and quotes", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
