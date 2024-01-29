"""CLI commands for insurance policies and claims."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    id_arg,
    int_arg,
    make_dispatch,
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
from standfast.money import parse_money
from standfast.validate import parse_date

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


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "policy", "insurance policies", _POLICY_COMMANDS)
    add_group(sub, "claim", "insurance claims", _CLAIM_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("policy", "create"): lambda db, args, actor: create_policy(
        db,
        actor=actor(args),
        kind=args.kind,
        insurer=args.insurer,
        policy_number=args.policy_number,
        cover_limit_cents=parse_money(args.cover_limit, field="cover limit"),
        excess_cents=parse_money(args.excess, field="excess"),
        premium_cents=parse_money(args.premium, field="premium"),
        valid_from=parse_date(args.valid_from, field="valid from"),
        valid_to=parse_date(args.valid_to, field="valid to"),
        notes=args.notes,
    ),
    ("policy", "show"): lambda db, args, actor: get_policy(
        db, args.policy_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("policy", "list"): lambda db, args, actor: list_policies(
        db, kind=args.kind, state=args.state, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("policy", "cancel"): lambda db, args, actor: cancel_policy(
        db, actor=actor(args), policy_id=args.policy_id, reason=args.reason
    ),
    ("policy", "renew"): lambda db, args, actor: renew_policy(
        db,
        actor=actor(args),
        policy_id=args.policy_id,
        valid_from=parse_date(args.valid_from, field="valid from"),
        valid_to=parse_date(args.valid_to, field="valid to"),
        premium_cents=(parse_money(args.premium, field="premium") if args.premium else None),
        cover_limit_cents=(
            parse_money(args.cover_limit, field="cover limit") if args.cover_limit else None
        ),
        excess_cents=parse_money(args.excess, field="excess") if args.excess else None,
    ),
    ("claim", "notify"): lambda db, args, actor: notify_claim(
        db,
        actor=actor(args),
        policy_id=args.policy_id,
        occurred_on=parse_date(args.occurred, field="occurred date"),
        notified_on=parse_date(args.notified, field="notified date"),
        description=args.description,
        amount_claimed_cents=parse_money(args.amount, field="amount claimed"),
        incident_id=args.incident_id,
        hire_id=args.hire_id,
        job_id=args.job_id,
    ),
    ("claim", "show"): lambda db, args, actor: get_claim(db, args.claim_id),
    ("claim", "list"): lambda db, args, actor: list_claims(
        db, status=args.status, policy_id=args.policy_id
    ),
    ("claim", "assess"): lambda db, args, actor: assess_claim(
        db, actor=actor(args), claim_id=args.claim_id
    ),
    ("claim", "settle"): lambda db, args, actor: settle_claim(
        db,
        actor=actor(args),
        claim_id=args.claim_id,
        settled_on=parse_date(args.settled_on, field="settled date"),
        amount_settled_cents=parse_money(args.amount, field="amount settled"),
        excess_applied_cents=(
            parse_money(args.excess, field="excess applied") if args.excess else None
        ),
    ),
    ("claim", "reject"): lambda db, args, actor: reject_claim(
        db, actor=actor(args), claim_id=args.claim_id, reason=args.reason
    ),
    ("claim", "close"): lambda db, args, actor: close_claim(
        db,
        actor=actor(args),
        claim_id=args.claim_id,
        closed_on=parse_date(args.closed_on, field="closed date"),
    ),
    ("report", "policy-expiry"): lambda db, args, actor: policy_expiry_report(
        db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
    ),
    ("report", "claims-ratio"): lambda db, args, actor: claims_ratio_report(db, year=args.year),
    ("report", "cover-check"): lambda db, args, actor: cover_check(
        db,
        kind=args.kind,
        value_cents=parse_money(args.value, field="value"),
        as_of=date_or_today(args.as_of, "as-of"),
    ),
    ("report", "hire-cover"): lambda db, args, actor: hire_cover_check(
        db, hire_id=args.hire_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "job-cover"): lambda db, args, actor: job_cover_check(
        db, job_id=args.job_id, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
