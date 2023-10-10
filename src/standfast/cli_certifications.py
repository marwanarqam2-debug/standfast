"""CLI commands for certification types, requirements, cards, training."""

from __future__ import annotations

import argparse
from datetime import date

from standfast.analytics.safety import expiring_certifications
from standfast.certification_types import (
    add_certification_requirement,
    create_certification_type,
    install_standard_requirements,
    list_certification_requirements,
    list_certification_types,
    remove_certification_requirement,
    set_certification_type_status,
)
from standfast.certifications import (
    get_certification,
    grant_certification,
    list_certifications,
    renew_certification,
    revoke_certification,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
from standfast.eligibility import crew_eligibility
from standfast.training import expiring_training, list_training, record_training
from standfast.validate import parse_date

JOB_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]
ROLES = ["supervisor", "advanced", "scaffolder", "labourer", "driver"]


_CERTIFICATION_TYPE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a certification type",
        (
            ("--code", {"required": True}),
            ("--name", {"required": True}),
            ("--validity-months", {"type": int, "help": "omit for a card that never expires"}),
            ("--category", {}),
            ("--notes", {}),
        ),
    ),
    ("list", "list certification types", (("--status", {"choices": ["active", "inactive"]}),)),
    (
        "status",
        "activate or deactivate a type",
        (("code", {}), ("status", {"choices": ["active", "inactive"]})),
    ),
)

_CERTIFICATION_REQUIREMENT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "require a card for a job kind and/or role",
        (
            ("--code", {"required": True}),
            ("--job-kind", {"choices": JOB_KINDS, "help": "omit for any job kind"}),
            ("--role", {"choices": ROLES, "help": "omit for any role"}),
        ),
    ),
    (
        "list",
        "list requirements",
        (("--job-kind", {"choices": JOB_KINDS}), ("--role", {"choices": ROLES})),
    ),
    ("remove", "remove a requirement", (("requirement_id", {"type": int}),)),
    ("install-standard", "install the standard requirement matrix", ()),
)

_CERTIFICATION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "grant",
        "grant a card to a crew member",
        (
            ("--member-id", {"type": int, "required": True}),
            ("--code", {"required": True}),
            ("--issued-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--expires-on", {"help": "printed expiry; default from type validity"}),
            ("--issuer", {}),
            ("--reference", {}),
            ("--category", {"help": "e.g. driving licence category C+E"}),
            ("--notes", {}),
        ),
    ),
    (
        "renew",
        "renew a card",
        (
            ("certification_id", {"type": int}),
            ("--issued-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--expires-on", {}),
            ("--issuer", {}),
            ("--reference", {}),
            ("--category", {}),
        ),
    ),
    (
        "revoke",
        "revoke a card",
        (
            ("certification_id", {"type": int}),
            ("--date", {"help": "revocation date (default: today)"}),
            ("--reason", {"required": True}),
        ),
    ),
    (
        "list",
        "list cards with derived status",
        (
            ("--member-id", {"type": int}),
            ("--crew-id", {"type": int}),
            ("--code", {}),
            ("--status", {"choices": ["valid", "expiring", "expired", "not_yet_valid", "revoked"]}),
            ("--as-of", {"help": "ISO date (default: today)"}),
        ),
    ),
    (
        "show",
        "show one card",
        (("certification_id", {"type": int}), ("--as-of", {"help": "ISO date (default: today)"})),
    ),
    (
        "eligibility",
        "may a crew do a job kind on a date?",
        (
            ("--crew-id", {"type": int, "required": True}),
            ("--job-kind", {"required": True, "choices": JOB_KINDS}),
            ("--date", {"help": "ISO date (default: today)"}),
        ),
    ),
)

_TRAINING_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record completed training",
        (
            ("--member-id", {"type": int, "required": True}),
            ("--title", {"required": True}),
            ("--completed-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--provider", {}),
            ("--expires-on", {"help": "refresher expiry, ISO date"}),
            ("--result", {"choices": ["pass", "fail", "attended"], "default": "attended"}),
            ("--code", {"help": "certification type this training supports"}),
            ("--reference", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list training records",
        (
            ("--member-id", {"type": int}),
            ("--crew-id", {"type": int}),
            ("--result", {"choices": ["pass", "fail", "attended"]}),
        ),
    ),
    (
        "expiring",
        "training expired or expiring soon",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 90}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "expiring-certifications",
        "cards expired or expiring soon",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 90}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "certification-type", "certification card types", _CERTIFICATION_TYPE_COMMANDS)
    add_group(
        sub,
        "certification-requirement",
        "which roles need which cards",
        _CERTIFICATION_REQUIREMENT_COMMANDS,
    )
    add_group(sub, "certification", "crew certification cards", _CERTIFICATION_COMMANDS)
    add_group(sub, "training", "training records", _TRAINING_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("certification-type", "add"): lambda db, args, actor: create_certification_type(
        db,
        actor=actor(args),
        code=args.code,
        name=args.name,
        validity_months=args.validity_months,
        category=args.category,
        notes=args.notes,
    ),
    ("certification-type", "list"): lambda db, args, actor: list_certification_types(
        db, status=args.status
    ),
    ("certification-type", "status"): lambda db, args, actor: set_certification_type_status(
        db, actor=actor(args), code=args.code, status=args.status
    ),
    ("certification-requirement", "add"): lambda db, args, actor: add_certification_requirement(
        db,
        actor=actor(args),
        code=args.code,
        job_kind=args.job_kind,
        role=args.role,
    ),
    ("certification-requirement", "list"): lambda db, args, actor: list_certification_requirements(
        db, job_kind=args.job_kind, role=args.role
    ),
    ("certification-requirement", "remove"): lambda db, args, actor: (
        remove_certification_requirement(db, actor=actor(args), requirement_id=args.requirement_id)
    ),
    ("certification-requirement", "install-standard"): lambda db, args, actor: (
        install_standard_requirements(db, actor=actor(args))
    ),
    ("certification", "grant"): lambda db, args, actor: grant_certification(
        db,
        actor=actor(args),
        member_id=args.member_id,
        code=args.code,
        issued_on=parse_date(args.issued_on, field="issued date"),
        expires_on=optional_date(args.expires_on, "expiry date"),
        issuer=args.issuer,
        reference=args.reference,
        category=args.category,
        notes=args.notes,
    ),
    ("certification", "renew"): lambda db, args, actor: renew_certification(
        db,
        actor=actor(args),
        certification_id=args.certification_id,
        issued_on=parse_date(args.issued_on, field="issued date"),
        expires_on=optional_date(args.expires_on, "expiry date"),
        issuer=args.issuer,
        reference=args.reference,
        category=args.category,
    ),
    ("certification", "revoke"): lambda db, args, actor: revoke_certification(
        db,
        actor=actor(args),
        certification_id=args.certification_id,
        revoked_on=optional_date(args.date, "revocation date") or date.today(),
        reason=args.reason,
    ),
    ("certification", "list"): lambda db, args, actor: list_certifications(
        db,
        member_id=args.member_id,
        crew_id=args.crew_id,
        code=args.code,
        status=args.status,
        as_of=optional_date(args.as_of, "as-of date"),
    ),
    ("certification", "show"): lambda db, args, actor: get_certification(
        db, args.certification_id, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("certification", "eligibility"): lambda db, args, actor: crew_eligibility(
        db,
        crew_id=args.crew_id,
        job_kind=args.job_kind,
        on_date=optional_date(args.date, "eligibility date") or date.today(),
    ),
    ("training", "record"): lambda db, args, actor: record_training(
        db,
        actor=actor(args),
        member_id=args.member_id,
        title=args.title,
        completed_on=parse_date(args.completed_on, field="completed date"),
        provider=args.provider,
        expires_on=optional_date(args.expires_on, "expiry date"),
        result=args.result,
        code=args.code,
        reference=args.reference,
        notes=args.notes,
    ),
    ("training", "list"): lambda db, args, actor: list_training(
        db, member_id=args.member_id, crew_id=args.crew_id, result=args.result
    ),
    ("training", "expiring"): lambda db, args, actor: expiring_training(
        db,
        as_of=optional_date(args.as_of, "as-of date"),
        within_days=args.within_days,
    ),
    ("report", "expiring-certifications"): lambda db, args, actor: expiring_certifications(
        db, as_of=optional_date(args.as_of, "as-of date"), within_days=args.within_days
    ),
}


dispatch = make_dispatch(_HANDLERS)
