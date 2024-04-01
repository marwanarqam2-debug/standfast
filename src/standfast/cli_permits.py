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
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    optional_date,
    reason_arg,
    text_arg,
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
            int_arg("--hire-id"),
            int_arg("--site-id"),
            int_arg("--job-id"),
            ("--external-reference", {}),
            ("--issued-by", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list permits with derived status",
        (
            int_arg("--hire-id"),
            int_arg("--site-id"),
            int_arg("--job-id"),
            ("--kind", {"choices": list(PERMIT_KINDS)}),
            ("--status", {"choices": ["pending", "approved", "cancelled", "revoked", "expired"]}),
            as_of_arg(),
        ),
    ),
    ("show", "show one permit", (id_arg("permit_id"),)),
    (
        "approve",
        "approve a pending permit",
        (id_arg("permit_id"), ("--date", {"help": "approval date (default: today)"})),
    ),
    (
        "cancel",
        "cancel a pending permit",
        (id_arg("permit_id"), reason_arg()),
    ),
    (
        "revoke",
        "revoke a pending or approved permit",
        (id_arg("permit_id"), reason_arg()),
    ),
    (
        "expiry",
        "approved permits expired or expiring",
        (
            as_of_arg(),
            int_arg("--within-days", default=30),
        ),
    ),
)

_RISK_ASSESSMENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft assessment",
        (
            text_arg("--title", required=True),
            text_arg("--assessor", required=True),
            ("--assessed-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            int_arg("--hire-id"),
            int_arg("--site-id"),
            int_arg("--job-id"),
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
            int_arg("--hire-id"),
            int_arg("--site-id"),
            int_arg("--job-id"),
            ("--status", {"choices": ["draft", "approved", "superseded"]}),
        ),
    ),
    ("show", "show one assessment with hazards", (id_arg("assessment_id"),)),
    (
        "hazard-add",
        "add a hazard to a draft",
        (
            id_arg("assessment_id"),
            ("--hazard", {"required": True, "metavar": "NAME:L:S:RL:RS:CONTROLS"}),
        ),
    ),
    (
        "hazard-remove",
        "remove a hazard from a draft",
        (id_arg("assessment_id"), id_arg("hazard_id")),
    ),
    (
        "approve",
        "approve a draft (approver must not be the assessor)",
        (id_arg("assessment_id"), ("--date", {"help": "approval date (default: today)"})),
    ),
    (
        "review",
        "record a review of an approved assessment",
        (
            id_arg("assessment_id"),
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
            as_of_arg(),
            int_arg("--within-days", default=30),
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
    ("permit", "create"): bind(create_permit, dates=("expires_on",), required_dates=("issued_on",)),
    ("permit", "list"): bind(list_permits, dates=("as_of",)),
    ("permit", "show"): bind(get_permit),
    ("permit", "approve"): bind(
        approve_permit, dates=("approved_on",), rename={"approved_on": "date"}
    ),
    ("permit", "cancel"): bind(cancel_permit),
    ("permit", "revoke"): bind(revoke_permit),
    ("permit", "expiry"): bind(permit_expiry_report, dates=("as_of",)),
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
    ("risk-assessment", "list"): bind(list_risk_assessments),
    ("risk-assessment", "show"): bind(get_risk_assessment),
    ("risk-assessment", "hazard-add"): lambda db, args, actor: add_hazard(
        db,
        actor=actor(args),
        assessment_id=args.assessment_id,
        hazard=_parse_hazard(args.hazard),
    ),
    ("risk-assessment", "hazard-remove"): bind(remove_hazard),
    ("risk-assessment", "approve"): bind(
        approve_risk_assessment, dates=("approved_on",), rename={"approved_on": "date"}
    ),
    ("risk-assessment", "review"): bind(
        record_rams_review,
        dates=("review_due_on",),
        required_dates=("reviewed_on",),
        rename={"reviewed_on": "date"},
    ),
    ("report", "permit-expiry"): bind(permit_expiry_report, dates=("as_of",)),
}


dispatch = make_dispatch(_HANDLERS)
