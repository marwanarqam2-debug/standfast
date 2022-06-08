"""CLI commands for certification types, requirements, cards, training."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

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
from standfast.eligibility import crew_eligibility
from standfast.safety_reports import expiring_certifications
from standfast.store import Database
from standfast.training import expiring_training, list_training, record_training
from standfast.validate import parse_date

NOT_HANDLED = object()

JOB_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]
ROLES = ["supervisor", "advanced", "scaffolder", "labourer", "driver"]


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    types = sub.add_parser("certification-type", help="certification card types").add_subparsers(
        dest="subcommand", required=True
    )
    add = types.add_parser("add", help="add a certification type")
    add.add_argument("--code", required=True)
    add.add_argument("--name", required=True)
    add.add_argument("--validity-months", type=int, help="omit for a card that never expires")
    add.add_argument("--category")
    add.add_argument("--notes")
    listing = types.add_parser("list", help="list certification types")
    listing.add_argument("--status", choices=["active", "inactive"])
    status = types.add_parser("status", help="activate or deactivate a type")
    status.add_argument("code")
    status.add_argument("status", choices=["active", "inactive"])

    requirements = sub.add_parser(
        "certification-requirement", help="which roles need which cards"
    ).add_subparsers(dest="subcommand", required=True)
    add = requirements.add_parser("add", help="require a card for a job kind and/or role")
    add.add_argument("--code", required=True)
    add.add_argument("--job-kind", choices=JOB_KINDS, help="omit for any job kind")
    add.add_argument("--role", choices=ROLES, help="omit for any role")
    listing = requirements.add_parser("list", help="list requirements")
    listing.add_argument("--job-kind", choices=JOB_KINDS)
    listing.add_argument("--role", choices=ROLES)
    remove = requirements.add_parser("remove", help="remove a requirement")
    remove.add_argument("requirement_id", type=int)
    requirements.add_parser("install-standard", help="install the standard requirement matrix")

    certification = sub.add_parser("certification", help="crew certification cards").add_subparsers(
        dest="subcommand", required=True
    )
    grant = certification.add_parser("grant", help="grant a card to a crew member")
    grant.add_argument("--member-id", type=int, required=True)
    grant.add_argument("--code", required=True)
    grant.add_argument("--issued-on", required=True, help="ISO date YYYY-MM-DD")
    grant.add_argument("--expires-on", help="printed expiry; default from type validity")
    grant.add_argument("--issuer")
    grant.add_argument("--reference")
    grant.add_argument("--category", help="e.g. driving licence category C+E")
    grant.add_argument("--notes")
    renew = certification.add_parser("renew", help="renew a card")
    renew.add_argument("certification_id", type=int)
    renew.add_argument("--issued-on", required=True, help="ISO date YYYY-MM-DD")
    renew.add_argument("--expires-on")
    renew.add_argument("--issuer")
    renew.add_argument("--reference")
    renew.add_argument("--category")
    revoke = certification.add_parser("revoke", help="revoke a card")
    revoke.add_argument("certification_id", type=int)
    revoke.add_argument("--date", help="revocation date (default: today)")
    revoke.add_argument("--reason", required=True)
    listing = certification.add_parser("list", help="list cards with derived status")
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--crew-id", type=int)
    listing.add_argument("--code")
    listing.add_argument(
        "--status",
        choices=["valid", "expiring", "expired", "not_yet_valid", "revoked"],
    )
    listing.add_argument("--as-of", help="ISO date (default: today)")
    show = certification.add_parser("show", help="show one card")
    show.add_argument("certification_id", type=int)
    show.add_argument("--as-of", help="ISO date (default: today)")
    eligibility = certification.add_parser(
        "eligibility", help="may a crew do a job kind on a date?"
    )
    eligibility.add_argument("--crew-id", type=int, required=True)
    eligibility.add_argument("--job-kind", required=True, choices=JOB_KINDS)
    eligibility.add_argument("--date", help="ISO date (default: today)")

    training = sub.add_parser("training", help="training records").add_subparsers(
        dest="subcommand", required=True
    )
    record = training.add_parser("record", help="record completed training")
    record.add_argument("--member-id", type=int, required=True)
    record.add_argument("--title", required=True)
    record.add_argument("--completed-on", required=True, help="ISO date YYYY-MM-DD")
    record.add_argument("--provider")
    record.add_argument("--expires-on", help="refresher expiry, ISO date")
    record.add_argument("--result", choices=["pass", "fail", "attended"], default="attended")
    record.add_argument("--code", help="certification type this training supports")
    record.add_argument("--reference")
    record.add_argument("--notes")
    listing = training.add_parser("list", help="list training records")
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--crew-id", type=int)
    listing.add_argument("--result", choices=["pass", "fail", "attended"])
    expiring = training.add_parser("expiring", help="training expired or expiring soon")
    expiring.add_argument("--as-of", help="ISO date (default: today)")
    expiring.add_argument("--within-days", type=int, default=90)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    expiring = report.add_parser("expiring-certifications", help="cards expired or expiring soon")
    expiring.add_argument("--as-of", help="ISO date (default: today)")
    expiring.add_argument("--within-days", type=int, default=90)


def _date(value: str | None, field: str) -> date | None:
    return parse_date(value, field=field) if value else None


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "certification-type":
        if subcommand == "add":
            return create_certification_type(
                db,
                actor=actor(args),
                code=args.code,
                name=args.name,
                validity_months=args.validity_months,
                category=args.category,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_certification_types(db, status=args.status)
        if subcommand == "status":
            return set_certification_type_status(
                db, actor=actor(args), code=args.code, status=args.status
            )

    if command == "certification-requirement":
        if subcommand == "add":
            return add_certification_requirement(
                db,
                actor=actor(args),
                code=args.code,
                job_kind=args.job_kind,
                role=args.role,
            )
        if subcommand == "list":
            return list_certification_requirements(db, job_kind=args.job_kind, role=args.role)
        if subcommand == "remove":
            return remove_certification_requirement(
                db, actor=actor(args), requirement_id=args.requirement_id
            )
        if subcommand == "install-standard":
            return install_standard_requirements(db, actor=actor(args))

    if command == "certification":
        if subcommand == "grant":
            return grant_certification(
                db,
                actor=actor(args),
                member_id=args.member_id,
                code=args.code,
                issued_on=parse_date(args.issued_on, field="issued date"),
                expires_on=_date(args.expires_on, "expiry date"),
                issuer=args.issuer,
                reference=args.reference,
                category=args.category,
                notes=args.notes,
            )
        if subcommand == "renew":
            return renew_certification(
                db,
                actor=actor(args),
                certification_id=args.certification_id,
                issued_on=parse_date(args.issued_on, field="issued date"),
                expires_on=_date(args.expires_on, "expiry date"),
                issuer=args.issuer,
                reference=args.reference,
                category=args.category,
            )
        if subcommand == "revoke":
            return revoke_certification(
                db,
                actor=actor(args),
                certification_id=args.certification_id,
                revoked_on=_date(args.date, "revocation date") or date.today(),
                reason=args.reason,
            )
        if subcommand == "list":
            return list_certifications(
                db,
                member_id=args.member_id,
                crew_id=args.crew_id,
                code=args.code,
                status=args.status,
                as_of=_date(args.as_of, "as-of date"),
            )
        if subcommand == "show":
            return get_certification(
                db, args.certification_id, as_of=_date(args.as_of, "as-of date")
            )
        if subcommand == "eligibility":
            return crew_eligibility(
                db,
                crew_id=args.crew_id,
                job_kind=args.job_kind,
                on_date=_date(args.date, "eligibility date") or date.today(),
            )

    if command == "training":
        if subcommand == "record":
            return record_training(
                db,
                actor=actor(args),
                member_id=args.member_id,
                title=args.title,
                completed_on=parse_date(args.completed_on, field="completed date"),
                provider=args.provider,
                expires_on=_date(args.expires_on, "expiry date"),
                result=args.result,
                code=args.code,
                reference=args.reference,
                notes=args.notes,
            )
        if subcommand == "list":
            return list_training(
                db, member_id=args.member_id, crew_id=args.crew_id, result=args.result
            )
        if subcommand == "expiring":
            return expiring_training(
                db,
                as_of=_date(args.as_of, "as-of date"),
                within_days=args.within_days,
            )

    if command == "report" and subcommand == "expiring-certifications":
        return expiring_certifications(
            db, as_of=_date(args.as_of, "as-of date"), within_days=args.within_days
        )

    return NOT_HANDLED
