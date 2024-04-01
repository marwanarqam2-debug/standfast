"""CLI commands for certification types, requirements and cards."""

from __future__ import annotations

import argparse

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
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.eligibility import crew_eligibility

JOB_KINDS = ["erect", "dismantle", "inspect", "deliver", "collect", "repair"]
ROLES = ["supervisor", "advanced", "scaffolder", "labourer", "driver"]


_CERTIFICATION_TYPE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a certification type",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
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
            text_arg("--code", required=True),
            ("--job-kind", {"choices": JOB_KINDS, "help": "omit for any job kind"}),
            ("--role", {"choices": ROLES, "help": "omit for any role"}),
        ),
    ),
    (
        "list",
        "list requirements",
        (("--job-kind", {"choices": JOB_KINDS}), ("--role", {"choices": ROLES})),
    ),
    ("remove", "remove a requirement", (id_arg("requirement_id"),)),
    ("install-standard", "install the standard requirement matrix", ()),
)

_CERTIFICATION_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "grant",
        "grant a card to a crew member",
        (
            int_arg("--member-id", required=True),
            text_arg("--code", required=True),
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
            id_arg("certification_id"),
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
            id_arg("certification_id"),
            ("--date", {"help": "revocation date (default: today)"}),
            reason_arg(),
        ),
    ),
    (
        "list",
        "list cards with derived status",
        (
            int_arg("--member-id"),
            int_arg("--crew-id"),
            ("--code", {}),
            ("--status", {"choices": ["valid", "expiring", "expired", "not_yet_valid", "revoked"]}),
            as_of_arg(),
        ),
    ),
    (
        "show",
        "show one card",
        (id_arg("certification_id"), as_of_arg()),
    ),
    (
        "eligibility",
        "may a crew do a job kind on a date?",
        (
            int_arg("--crew-id", required=True),
            ("--job-kind", {"required": True, "choices": JOB_KINDS}),
            ("--date", {"help": "ISO date (default: today)"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "expiring-certifications",
        "cards expired or expiring soon",
        (
            as_of_arg(),
            int_arg("--within-days", default=90),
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


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("certification-type", "add"): bind(create_certification_type),
    ("certification-type", "list"): bind(list_certification_types),
    ("certification-type", "status"): bind(set_certification_type_status),
    ("certification-requirement", "add"): bind(add_certification_requirement),
    ("certification-requirement", "list"): bind(list_certification_requirements),
    ("certification-requirement", "remove"): lambda db, args, actor: (
        remove_certification_requirement(db, actor=actor(args), requirement_id=args.requirement_id)
    ),
    ("certification-requirement", "install-standard"): lambda db, args, actor: (
        install_standard_requirements(db, actor=actor(args))
    ),
    ("certification", "grant"): bind(
        grant_certification, dates=("expires_on",), required_dates=("issued_on",)
    ),
    ("certification", "renew"): bind(
        renew_certification, dates=("expires_on",), required_dates=("issued_on",)
    ),
    ("certification", "revoke"): bind(
        revoke_certification, dates=("revoked_on",), rename={"revoked_on": "date"}
    ),
    ("certification", "list"): bind(list_certifications, dates=("as_of",)),
    ("certification", "show"): bind(get_certification, dates=("as_of",)),
    ("certification", "eligibility"): bind(
        crew_eligibility, dates=("on_date",), rename={"on_date": "date"}
    ),
    ("report", "expiring-certifications"): bind(expiring_certifications, dates=("as_of",)),
}


dispatch = make_dispatch(_HANDLERS)
