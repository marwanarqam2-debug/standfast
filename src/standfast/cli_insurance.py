"""CLI commands for insurance policies and claims."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch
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


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    policy = sub.add_parser("policy", help="insurance policies").add_subparsers(
        dest="subcommand", required=True
    )
    create = policy.add_parser("create", help="record an insurance policy")
    create.add_argument("--kind", required=True, choices=list(POLICY_KINDS))
    create.add_argument("--insurer", required=True)
    create.add_argument("--policy-number", required=True)
    create.add_argument("--cover-limit", required=True, help="decimal amount")
    create.add_argument("--excess", default="0", help="decimal amount")
    create.add_argument("--premium", default="0", help="decimal amount")
    create.add_argument("--valid-from", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--valid-to", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--notes")
    show = policy.add_parser("show", help="show a policy with its claims")
    show.add_argument("policy_id", type=int)
    show.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    listing = policy.add_parser("list", help="list policies")
    listing.add_argument("--kind", choices=list(POLICY_KINDS))
    listing.add_argument("--state", choices=["active", "pending", "expired", "cancelled"])
    listing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    cancel = policy.add_parser("cancel", help="cancel a policy with a reason")
    cancel.add_argument("policy_id", type=int)
    cancel.add_argument("--reason", required=True)
    renew = policy.add_parser("renew", help="renew a policy for a new period")
    renew.add_argument("policy_id", type=int)
    renew.add_argument("--valid-from", required=True, help="ISO YYYY-MM-DD")
    renew.add_argument("--valid-to", required=True, help="ISO YYYY-MM-DD")
    renew.add_argument("--premium", help="decimal amount (default: previous)")
    renew.add_argument("--cover-limit", help="decimal amount (default: previous)")
    renew.add_argument("--excess", help="decimal amount (default: previous)")
    claim = sub.add_parser("claim", help="insurance claims").add_subparsers(
        dest="subcommand", required=True
    )
    notify = claim.add_parser("notify", help="notify a claim against a policy")
    notify.add_argument("--policy-id", type=int, required=True)
    notify.add_argument("--occurred", required=True, help="ISO YYYY-MM-DD")
    notify.add_argument("--notified", required=True, help="ISO YYYY-MM-DD")
    notify.add_argument("--description", required=True)
    notify.add_argument("--amount", required=True, help="decimal amount claimed")
    notify.add_argument("--incident-id", type=int)
    notify.add_argument("--hire-id", type=int)
    notify.add_argument("--job-id", type=int)
    claim_show = claim.add_parser("show", help="show a claim")
    claim_show.add_argument("claim_id", type=int)
    claim_list = claim.add_parser("list", help="list claims")
    claim_list.add_argument("--status", choices=list(CLAIM_STATUSES))
    claim_list.add_argument("--policy-id", type=int)
    assess = claim.add_parser("assess", help="mark a claim assessed")
    assess.add_argument("claim_id", type=int)
    settle = claim.add_parser("settle", help="settle a claim (excess applied)")
    settle.add_argument("claim_id", type=int)
    settle.add_argument("--settled-on", required=True, help="ISO YYYY-MM-DD")
    settle.add_argument("--amount", required=True, help="decimal amount paid by insurer")
    settle.add_argument("--excess", help="decimal excess applied (default: policy excess)")
    reject = claim.add_parser("reject", help="reject a claim with a reason")
    reject.add_argument("claim_id", type=int)
    reject.add_argument("--reason", required=True)
    close = claim.add_parser("close", help="close a settled or rejected claim")
    close.add_argument("claim_id", type=int)
    close.add_argument("--closed-on", required=True, help="ISO YYYY-MM-DD")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    expiry = report.add_parser("policy-expiry", help="policies expiring soon or expired")
    expiry.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    expiry.add_argument("--within-days", type=int, default=30)
    ratio = report.add_parser("claims-ratio", help="settled claims vs premium by kind")
    ratio.add_argument("--year", type=int, required=True)
    cover = report.add_parser("cover-check", help="is a value covered on a date")
    cover.add_argument("--kind", required=True, choices=list(POLICY_KINDS))
    cover.add_argument("--value", required=True, help="decimal amount")
    cover.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    hire_cover = report.add_parser("hire-cover", help="plant cover vs kit out on a hire")
    hire_cover.add_argument("hire_id", type=int)
    hire_cover.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    job_cover = report.add_parser("job-cover", help="plant cover for a job's hire")
    job_cover.add_argument("job_id", type=int)
    job_cover.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")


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
