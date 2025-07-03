"""CLI commands for customer onboarding cases."""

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
from standfast.onboarding import (
    CASE_STATUSES,
    CHECK_KINDS,
    CHECK_OUTCOMES,
    activate_case,
    approve_case,
    get_case,
    list_cases,
    onboarding_summary,
    open_case,
    record_check,
    reject_case,
    withdraw_case,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "open",
        "open an onboarding case (no customer exists yet)",
        (
            text_arg("--company-name", required=True),
            ("--opened-on", {"required": True, "help": "ISO date"}),
            text_arg("--contact-name"),
            text_arg("--email"),
            text_arg("--phone"),
            text_arg("--address"),
            ("--credit-limit", {"default": "0", "help": "requested limit, e.g. 5000.00"}),
            int_arg("--payment-terms-days", default=30),
            text_arg("--site-name"),
            text_arg("--site-address"),
            text_arg("--site-access-notes"),
            text_arg("--notes"),
        ),
    ),
    ("list", "list onboarding cases", (("--status", {"choices": list(CASE_STATUSES)}),)),
    ("show", "show one case with its checks", (id_arg("case_id"),)),
    (
        "check",
        "record a credit, insurance or site-survey check",
        (
            id_arg("case_id"),
            ("--check-kind", {"choices": list(CHECK_KINDS), "required": True}),
            ("--outcome", {"choices": list(CHECK_OUTCOMES), "required": True}),
            text_arg("--detail", required=True),
            ("--checked-on", {"required": True, "help": "ISO date"}),
            text_arg("--evidence-ref"),
        ),
    ),
    (
        "approve",
        "approve a case whose checks all pass (not the opener)",
        (
            id_arg("case_id"),
            ("--approved-on", {"required": True, "help": "ISO date"}),
            text_arg("--approval-notes"),
        ),
    ),
    (
        "reject",
        "reject a case with a reason (not the opener)",
        (
            id_arg("case_id"),
            ("--rejected-on", {"required": True, "help": "ISO date"}),
            reason_arg(),
        ),
    ),
    ("withdraw", "opener withdraws a live case", (id_arg("case_id"), reason_arg())),
    (
        "activate",
        "create the customer and first site, atomically",
        (id_arg("case_id"), ("--activated-on", {"required": True, "help": "ISO date"})),
    ),
    ("summary", "onboarding funnel and check outcomes", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("onboarding", "open"): bind(
        open_case,
        required_dates=("opened_on",),
        money=("requested_credit_limit_cents",),
        rename={"requested_credit_limit_cents": "credit_limit"},
    ),
    ("onboarding", "list"): bind(list_cases),
    ("onboarding", "show"): bind(get_case),
    ("onboarding", "check"): bind(record_check, required_dates=("checked_on",)),
    ("onboarding", "approve"): bind(approve_case, required_dates=("approved_on",)),
    ("onboarding", "reject"): bind(reject_case, required_dates=("rejected_on",)),
    ("onboarding", "withdraw"): bind(withdraw_case),
    ("onboarding", "activate"): bind(activate_case, required_dates=("activated_on",)),
    ("onboarding", "summary"): bind(onboarding_summary, today_dates=("as_of",)),
    ("report", "onboarding"): bind(onboarding_summary, today_dates=("as_of",)),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("onboarding", "onboarding funnel and check outcomes", (as_of_arg(),)),
)

register, register_reports, dispatch = cli_module(
    groups=(("onboarding", "customer onboarding cases", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
