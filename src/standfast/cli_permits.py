"""CLI commands for permits to work and risk assessments (RAMS).

Hazard rows use a compact shorthand, repeatable on create and
hazard-add::

    --hazard "Fall from height:3:5:1:5:Harness clipped to ledger"

that is ``name:likelihood:severity:residual-likelihood:
residual-severity:controls`` with each factor 1-5. Controls may
contain further colons; the hazard name may not.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.errors import ValidationError
from standfast.permits import (
    PERMIT_KINDS,
    approve_permit,
    cancel_permit,
    create_permit,
    get_permit,
    list_permits,
    permit_expiry_report,
    revoke_permit,
)
from standfast.risk_assessments import (
    Hazard,
    add_hazard,
    approve_risk_assessment,
    create_risk_assessment,
    get_risk_assessment,
    list_risk_assessments,
    record_rams_review,
    remove_hazard,
)
from standfast.store import Database
from standfast.validate import parse_date

NOT_HANDLED = object()


def _parse_hazard(value: str) -> Hazard:
    parts = value.split(":", 5)
    if len(parts) != 6 or not parts[0].strip() or not parts[5].strip():
        raise ValidationError(
            "hazard must be 'name:likelihood:severity:residual-likelihood:"
            f"residual-severity:controls': {value!r}",
            code="hazard_format_invalid",
        )
    try:
        likelihood, severity, residual_likelihood, residual_severity = (
            int(part) for part in parts[1:5]
        )
    except ValueError:
        raise ValidationError(
            f"hazard factors must be whole numbers 1-5: {value!r}",
            code="hazard_format_invalid",
        ) from None
    return Hazard(
        hazard=parts[0].strip(),
        likelihood=likelihood,
        severity=severity,
        controls=parts[5].strip(),
        residual_likelihood=residual_likelihood,
        residual_severity=residual_severity,
    )


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    permit = sub.add_parser("permit", help="permits to work").add_subparsers(
        dest="subcommand", required=True
    )
    create = permit.add_parser("create", help="create a pending permit")
    create.add_argument("--kind", required=True, choices=list(PERMIT_KINDS))
    create.add_argument("--issued-on", required=True, help="ISO date YYYY-MM-DD")
    create.add_argument("--expires-on", help="ISO date; omit for open-ended")
    create.add_argument("--hire-id", type=int)
    create.add_argument("--site-id", type=int)
    create.add_argument("--job-id", type=int)
    create.add_argument("--external-reference")
    create.add_argument("--issued-by")
    create.add_argument("--notes")
    listing = permit.add_parser("list", help="list permits with derived status")
    listing.add_argument("--hire-id", type=int)
    listing.add_argument("--site-id", type=int)
    listing.add_argument("--job-id", type=int)
    listing.add_argument("--kind", choices=list(PERMIT_KINDS))
    listing.add_argument(
        "--status",
        choices=["pending", "approved", "cancelled", "revoked", "expired"],
    )
    listing.add_argument("--as-of", help="ISO date (default: today)")
    show = permit.add_parser("show", help="show one permit")
    show.add_argument("permit_id", type=int)
    approve = permit.add_parser("approve", help="approve a pending permit")
    approve.add_argument("permit_id", type=int)
    approve.add_argument("--date", help="approval date (default: today)")
    cancel = permit.add_parser("cancel", help="cancel a pending permit")
    cancel.add_argument("permit_id", type=int)
    cancel.add_argument("--reason", required=True)
    revoke = permit.add_parser("revoke", help="revoke a pending or approved permit")
    revoke.add_argument("permit_id", type=int)
    revoke.add_argument("--reason", required=True)
    expiry = permit.add_parser("expiry", help="approved permits expired or expiring")
    expiry.add_argument("--as-of", help="ISO date (default: today)")
    expiry.add_argument("--within-days", type=int, default=30)

    rams = sub.add_parser(
        "risk-assessment", help="risk assessments and method statements"
    ).add_subparsers(dest="subcommand", required=True)
    create = rams.add_parser("create", help="create a draft assessment")
    create.add_argument("--title", required=True)
    create.add_argument("--assessor", required=True)
    create.add_argument("--assessed-on", required=True, help="ISO date YYYY-MM-DD")
    create.add_argument("--hire-id", type=int)
    create.add_argument("--site-id", type=int)
    create.add_argument("--job-id", type=int)
    create.add_argument("--review-due-on", help="ISO date")
    create.add_argument("--supersedes-id", type=int, help="approved assessment replaced")
    create.add_argument(
        "--hazard",
        action="append",
        metavar="NAME:L:S:RL:RS:CONTROLS",
        help="hazard row, repeatable; factors 1-5",
    )
    create.add_argument("--notes")
    listing = rams.add_parser("list", help="list assessments with hazards")
    listing.add_argument("--hire-id", type=int)
    listing.add_argument("--site-id", type=int)
    listing.add_argument("--job-id", type=int)
    listing.add_argument("--status", choices=["draft", "approved", "superseded"])
    show = rams.add_parser("show", help="show one assessment with hazards")
    show.add_argument("assessment_id", type=int)
    hazard_add = rams.add_parser("hazard-add", help="add a hazard to a draft")
    hazard_add.add_argument("assessment_id", type=int)
    hazard_add.add_argument("--hazard", required=True, metavar="NAME:L:S:RL:RS:CONTROLS")
    hazard_remove = rams.add_parser("hazard-remove", help="remove a hazard from a draft")
    hazard_remove.add_argument("assessment_id", type=int)
    hazard_remove.add_argument("hazard_id", type=int)
    approve = rams.add_parser("approve", help="approve a draft (approver must not be the assessor)")
    approve.add_argument("assessment_id", type=int)
    approve.add_argument("--date", help="approval date (default: today)")
    review = rams.add_parser("review", help="record a review of an approved assessment")
    review.add_argument("assessment_id", type=int)
    review.add_argument("--date", required=True, help="review date, ISO YYYY-MM-DD")
    review.add_argument("--review-due-on", help="next review due, ISO date")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    expiry = report.add_parser("permit-expiry", help="approved permits expired or expiring soon")
    expiry.add_argument("--as-of", help="ISO date (default: today)")
    expiry.add_argument("--within-days", type=int, default=30)


def _date(value: str | None, field: str) -> date | None:
    return parse_date(value, field=field) if value else None


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "permit":
        if subcommand == "create":
            return create_permit(
                db,
                actor=actor(args),
                kind=args.kind,
                issued_on=parse_date(args.issued_on, field="issued date"),
                expires_on=_date(args.expires_on, "expiry date"),
                hire_id=args.hire_id,
                site_id=args.site_id,
                job_id=args.job_id,
                external_reference=args.external_reference,
                issued_by=args.issued_by,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_permits(
                db,
                hire_id=args.hire_id,
                site_id=args.site_id,
                job_id=args.job_id,
                kind=args.kind,
                status=args.status,
                as_of=_date(args.as_of, "as-of date"),
            )
        if subcommand == "show":
            return get_permit(db, args.permit_id)
        if subcommand == "approve":
            return approve_permit(
                db,
                actor=actor(args),
                permit_id=args.permit_id,
                approved_on=_date(args.date, "approval date"),
            )
        if subcommand == "cancel":
            return cancel_permit(
                db, actor=actor(args), permit_id=args.permit_id, reason=args.reason
            )
        if subcommand == "revoke":
            return revoke_permit(
                db, actor=actor(args), permit_id=args.permit_id, reason=args.reason
            )
        if subcommand == "expiry":
            return permit_expiry_report(
                db, as_of=_date(args.as_of, "as-of date"), within_days=args.within_days
            )

    if command == "risk-assessment":
        if subcommand == "create":
            return create_risk_assessment(
                db,
                actor=actor(args),
                title=args.title,
                assessor=args.assessor,
                assessed_on=parse_date(args.assessed_on, field="assessed date"),
                hire_id=args.hire_id,
                site_id=args.site_id,
                job_id=args.job_id,
                review_due_on=_date(args.review_due_on, "review due date"),
                supersedes_id=args.supersedes_id,
                hazards=tuple(_parse_hazard(value) for value in args.hazard or []),
                notes=args.notes,
            )
        if subcommand == "list":
            return list_risk_assessments(
                db,
                hire_id=args.hire_id,
                site_id=args.site_id,
                job_id=args.job_id,
                status=args.status,
            )
        if subcommand == "show":
            return get_risk_assessment(db, args.assessment_id)
        if subcommand == "hazard-add":
            return add_hazard(
                db,
                actor=actor(args),
                assessment_id=args.assessment_id,
                hazard=_parse_hazard(args.hazard),
            )
        if subcommand == "hazard-remove":
            return remove_hazard(
                db,
                actor=actor(args),
                assessment_id=args.assessment_id,
                hazard_id=args.hazard_id,
            )
        if subcommand == "approve":
            return approve_risk_assessment(
                db,
                actor=actor(args),
                assessment_id=args.assessment_id,
                approved_on=_date(args.date, "approval date"),
            )
        if subcommand == "review":
            return record_rams_review(
                db,
                actor=actor(args),
                assessment_id=args.assessment_id,
                reviewed_on=parse_date(args.date, field="review date"),
                review_due_on=_date(args.review_due_on, "review due date"),
            )

    if command == "report" and subcommand == "permit-expiry":
        return permit_expiry_report(
            db, as_of=_date(args.as_of, "as-of date"), within_days=args.within_days
        )

    return NOT_HANDLED
