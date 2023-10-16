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

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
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
from standfast.validate import parse_date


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


_PERMIT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a pending permit",
        (
            ("--kind", {"required": True, "choices": list(PERMIT_KINDS)}),
            ("--issued-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--expires-on", {"help": "ISO date; omit for open-ended"}),
            ("--hire-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--external-reference", {}),
            ("--issued-by", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list permits with derived status",
        (
            ("--hire-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--kind", {"choices": list(PERMIT_KINDS)}),
            ("--status", {"choices": ["pending", "approved", "cancelled", "revoked", "expired"]}),
            ("--as-of", {"help": "ISO date (default: today)"}),
        ),
    ),
    ("show", "show one permit", (("permit_id", {"type": int}),)),
    (
        "approve",
        "approve a pending permit",
        (("permit_id", {"type": int}), ("--date", {"help": "approval date (default: today)"})),
    ),
    (
        "cancel",
        "cancel a pending permit",
        (("permit_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "revoke",
        "revoke a pending or approved permit",
        (("permit_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "expiry",
        "approved permits expired or expiring",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 30}),
        ),
    ),
)

_RISK_ASSESSMENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft assessment",
        (
            ("--title", {"required": True}),
            ("--assessor", {"required": True}),
            ("--assessed-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--hire-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--review-due-on", {"help": "ISO date"}),
            ("--supersedes-id", {"type": int, "help": "approved assessment replaced"}),
            (
                "--hazard",
                {
                    "action": "append",
                    "metavar": "NAME:L:S:RL:RS:CONTROLS",
                    "help": "hazard row, repeatable; factors 1-5",
                },
            ),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list assessments with hazards",
        (
            ("--hire-id", {"type": int}),
            ("--site-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--status", {"choices": ["draft", "approved", "superseded"]}),
        ),
    ),
    ("show", "show one assessment with hazards", (("assessment_id", {"type": int}),)),
    (
        "hazard-add",
        "add a hazard to a draft",
        (
            ("assessment_id", {"type": int}),
            ("--hazard", {"required": True, "metavar": "NAME:L:S:RL:RS:CONTROLS"}),
        ),
    ),
    (
        "hazard-remove",
        "remove a hazard from a draft",
        (("assessment_id", {"type": int}), ("hazard_id", {"type": int})),
    ),
    (
        "approve",
        "approve a draft (approver must not be the assessor)",
        (("assessment_id", {"type": int}), ("--date", {"help": "approval date (default: today)"})),
    ),
    (
        "review",
        "record a review of an approved assessment",
        (
            ("assessment_id", {"type": int}),
            ("--date", {"required": True, "help": "review date, ISO YYYY-MM-DD"}),
            ("--review-due-on", {"help": "next review due, ISO date"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "permit-expiry",
        "approved permits expired or expiring soon",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 30}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "permit", "permits to work", _PERMIT_COMMANDS)
    add_group(
        sub, "risk-assessment", "risk assessments and method statements", _RISK_ASSESSMENT_COMMANDS
    )


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("permit", "create"): lambda db, args, actor: create_permit(
        db,
        actor=actor(args),
        kind=args.kind,
        issued_on=parse_date(args.issued_on, field="issued date"),
        expires_on=optional_date(args.expires_on, "expiry date"),
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        external_reference=args.external_reference,
        issued_by=args.issued_by,
        notes=args.notes,
    ),
    ("permit", "list"): lambda db, args, actor: list_permits(
        db,
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        kind=args.kind,
        status=args.status,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("permit", "show"): lambda db, args, actor: get_permit(db, args.permit_id),
    ("permit", "approve"): lambda db, args, actor: approve_permit(
        db,
        actor=actor(args),
        permit_id=args.permit_id,
        approved_on=optional_date(args.date, "approval date"),
    ),
    ("permit", "cancel"): lambda db, args, actor: cancel_permit(
        db, actor=actor(args), permit_id=args.permit_id, reason=args.reason
    ),
    ("permit", "revoke"): lambda db, args, actor: revoke_permit(
        db, actor=actor(args), permit_id=args.permit_id, reason=args.reason
    ),
    ("permit", "expiry"): lambda db, args, actor: permit_expiry_report(
        db, as_of=optional_date(args.as_of, "as-of date"), within_days=args.within_days
    ),
    ("risk-assessment", "create"): lambda db, args, actor: create_risk_assessment(
        db,
        actor=actor(args),
        title=args.title,
        assessor=args.assessor,
        assessed_on=parse_date(args.assessed_on, field="assessed date"),
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        review_due_on=optional_date(args.review_due_on, "review due date"),
        supersedes_id=args.supersedes_id,
        hazards=tuple(_parse_hazard(value) for value in args.hazard or []),
        notes=args.notes,
    ),
    ("risk-assessment", "list"): lambda db, args, actor: list_risk_assessments(
        db,
        hire_id=args.hire_id,
        site_id=args.site_id,
        job_id=args.job_id,
        status=args.status,
    ),
    ("risk-assessment", "show"): lambda db, args, actor: get_risk_assessment(
        db, args.assessment_id
    ),
    ("risk-assessment", "hazard-add"): lambda db, args, actor: add_hazard(
        db,
        actor=actor(args),
        assessment_id=args.assessment_id,
        hazard=_parse_hazard(args.hazard),
    ),
    ("risk-assessment", "hazard-remove"): lambda db, args, actor: remove_hazard(
        db,
        actor=actor(args),
        assessment_id=args.assessment_id,
        hazard_id=args.hazard_id,
    ),
    ("risk-assessment", "approve"): lambda db, args, actor: approve_risk_assessment(
        db,
        actor=actor(args),
        assessment_id=args.assessment_id,
        approved_on=optional_date(args.date, "approval date"),
    ),
    ("risk-assessment", "review"): lambda db, args, actor: record_rams_review(
        db,
        actor=actor(args),
        assessment_id=args.assessment_id,
        reviewed_on=parse_date(args.date, field="review date"),
        review_due_on=optional_date(args.review_due_on, "review due date"),
    ),
    ("report", "permit-expiry"): lambda db, args, actor: permit_expiry_report(
        db, as_of=optional_date(args.as_of, "as-of date"), within_days=args.within_days
    ),
}


dispatch = make_dispatch(_HANDLERS)
