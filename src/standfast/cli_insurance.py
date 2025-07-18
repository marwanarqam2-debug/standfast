"""CLI commands for insurance policies and claims."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.insurance import (
    POLICY_KINDS,
    cancel_policy,
    create_policy,
    get_policy,
    list_policies,
    renew_policy,
)
from standfast.insurance_claims import (
    CLAIM_STATUSES,
    assess_claim,
    close_claim,
    get_claim,
    list_claims,
    notify_claim,
    reject_claim,
    settle_claim,
)
from standfast.insurance_reports import (
    claims_ratio_report,
    cover_check,
    hire_cover_check,
    job_cover_check,
    policy_expiry_report,
)

_POLICY_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "record an insurance policy",
        (
            ("--kind", {"required": True, "choices": list(POLICY_KINDS)}),
            text_arg("--insurer", required=True),
            text_arg("--policy-number", required=True),
            ("--cover-limit", {"required": True, "help": "decimal amount"}),
            ("--excess", {"default": "0", "help": "decimal amount"}),
            ("--premium", {"default": "0", "help": "decimal amount"}),
            ("--valid-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--valid-to", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--notes", {}),
        ),
    ),
    (
        "show",
        "show a policy with its claims",
        (id_arg("policy_id"), ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})),
    ),
    (
        "list",
        "list policies",
        (
            ("--kind", {"choices": list(POLICY_KINDS)}),
            ("--state", {"choices": ["active", "pending", "expired", "cancelled"]}),
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "cancel",
        "cancel a policy with a reason",
        (id_arg("policy_id"), reason_arg()),
    ),
    (
        "renew",
        "renew a policy for a new period",
        (
            id_arg("policy_id"),
            ("--valid-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--valid-to", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--premium", {"help": "decimal amount (default: previous)"}),
            ("--cover-limit", {"help": "decimal amount (default: previous)"}),
            ("--excess", {"help": "decimal amount (default: previous)"}),
        ),
    ),
)

_CLAIM_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "notify",
        "notify a claim against a policy",
        (
            int_arg("--policy-id", required=True),
            ("--occurred", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--notified", {"required": True, "help": "ISO YYYY-MM-DD"}),
            text_arg("--description", required=True),
            ("--amount", {"required": True, "help": "decimal amount claimed"}),
            int_arg("--incident-id"),
            int_arg("--hire-id"),
            int_arg("--job-id"),
        ),
    ),
    ("show", "show a claim", (id_arg("claim_id"),)),
    (
        "list",
        "list claims",
        (("--status", {"choices": list(CLAIM_STATUSES)}), int_arg("--policy-id")),
    ),
    ("assess", "mark a claim assessed", (id_arg("claim_id"),)),
    (
        "settle",
        "settle a claim (excess applied)",
        (
            id_arg("claim_id"),
            ("--settled-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--amount", {"required": True, "help": "decimal amount paid by insurer"}),
            ("--excess", {"help": "decimal excess applied (default: policy excess)"}),
        ),
    ),
    (
        "reject",
        "reject a claim with a reason",
        (id_arg("claim_id"), reason_arg()),
    ),
    (
        "close",
        "close a settled or rejected claim",
        (
            id_arg("claim_id"),
            ("--closed-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "policy-expiry",
        "policies expiring soon or expired",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            int_arg("--within-days", default=30),
        ),
    ),
    (
        "claims-ratio",
        "settled claims vs premium by kind",
        (int_arg("--year", required=True),),
    ),
    (
        "cover-check",
        "is a value covered on a date",
        (
            ("--kind", {"required": True, "choices": list(POLICY_KINDS)}),
            ("--value", {"required": True, "help": "decimal amount"}),
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "hire-cover",
        "plant cover vs kit out on a hire",
        (id_arg("hire_id"), ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})),
    ),
    (
        "job-cover",
        "plant cover for a job's hire",
        (id_arg("job_id"), ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})),
    ),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("policy", "create"): bind(
        create_policy,
        required_dates=("valid_from", "valid_to"),
        money=("cover_limit_cents", "excess_cents", "premium_cents"),
        rename={
            "cover_limit_cents": "cover_limit",
            "excess_cents": "excess",
            "premium_cents": "premium",
        },
    ),
    ("policy", "show"): bind(get_policy, today_dates=("as_of",)),
    ("policy", "list"): bind(list_policies, today_dates=("as_of",)),
    ("policy", "cancel"): bind(cancel_policy),
    ("policy", "renew"): bind(
        renew_policy,
        required_dates=("valid_from", "valid_to"),
        optional_money_params=("premium_cents", "cover_limit_cents", "excess_cents"),
        rename={
            "premium_cents": "premium",
            "cover_limit_cents": "cover_limit",
            "excess_cents": "excess",
        },
    ),
    ("claim", "notify"): bind(
        notify_claim,
        required_dates=("occurred_on", "notified_on"),
        money=("amount_claimed_cents",),
        rename={
            "occurred_on": "occurred",
            "notified_on": "notified",
            "amount_claimed_cents": "amount",
        },
    ),
    ("claim", "show"): bind(get_claim),
    ("claim", "list"): bind(list_claims),
    ("claim", "assess"): bind(assess_claim),
    ("claim", "settle"): bind(
        settle_claim,
        required_dates=("settled_on",),
        money=("amount_settled_cents",),
        optional_money_params=("excess_applied_cents",),
        rename={"amount_settled_cents": "amount", "excess_applied_cents": "excess"},
    ),
    ("claim", "reject"): bind(reject_claim),
    ("claim", "close"): bind(close_claim, required_dates=("closed_on",)),
    ("report", "policy-expiry"): bind(policy_expiry_report, today_dates=("as_of",)),
    ("report", "claims-ratio"): bind(claims_ratio_report),
    ("report", "cover-check"): bind(
        cover_check,
        today_dates=("as_of",),
        money=("value_cents",),
        rename={"value_cents": "value"},
    ),
    ("report", "hire-cover"): bind(hire_cover_check, today_dates=("as_of",)),
    ("report", "job-cover"): bind(job_cover_check, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("policy", "insurance policies", _POLICY_COMMANDS),
        ("claim", "insurance claims", _CLAIM_COMMANDS),
    ),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
