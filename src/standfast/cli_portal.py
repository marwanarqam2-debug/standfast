"""CLI commands for portal packs and access grants (record only)."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.portal_access import (
    GRANT_STATES,
    GRANT_STATUSES,
    check_access,
    create_grant,
    get_grant,
    list_grants,
    revoke_grant,
)
from standfast.portal_access_reports import access_log, access_summary, expiring_grants
from standfast.portal_packs import (
    CADENCES,
    PACK_STATUSES,
    archive_pack,
    create_pack,
    due_packs,
    generate_pack,
    get_pack,
    list_packs,
    pause_pack,
    resume_pack,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "define a scheduled customer pack (record only, never sent)",
        (
            int_arg("--customer-id", required=True),
            text_arg("--name", required=True),
            text_arg(
                "--sections",
                required=True,
                help_text="comma-separated: hires,invoices,inspections,requests,balance,contracts",
            ),
            ("--cadence", {"choices": list(CADENCES), "required": True}),
            ("--first-due-on", {"required": True, "help": "ISO date"}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list portal packs",
        (
            ("--status", {"choices": list(PACK_STATUSES)}),
            int_arg("--customer-id"),
        ),
    ),
    ("show", "show one pack with its generation log", (id_arg("pack_id"),)),
    ("due", "active packs due on or before a date", (as_of_arg(),)),
    (
        "generate",
        "generate a pack document and log it (nothing is sent)",
        (
            id_arg("pack_id"),
            ("--generated-on", {"required": True, "help": "ISO date"}),
            int_arg("--grant-id"),
        ),
    ),
    ("pause", "pause a pack", (id_arg("pack_id"),)),
    ("resume", "resume a paused pack", (id_arg("pack_id"),)),
    ("archive", "archive a pack", (id_arg("pack_id"),)),
    (
        "grant-add",
        "grant a customer contact portal sections for a date window",
        (
            int_arg("--customer-id", required=True),
            text_arg("--contact-name", required=True),
            text_arg("--contact-email", required=True),
            text_arg("--sections", required=True, help_text="comma-separated pack sections"),
            ("--valid-from", {"required": True, "help": "ISO date"}),
            ("--valid-to", {"required": True, "help": "ISO date"}),
            ("--notes", {}),
        ),
    ),
    (
        "grant-list",
        "list portal access grants",
        (
            as_of_arg(),
            ("--status", {"choices": list(GRANT_STATUSES)}),
            ("--state", {"choices": list(GRANT_STATES)}),
            int_arg("--customer-id"),
        ),
    ),
    ("grant-show", "show one grant with its access log", (id_arg("grant_id"), as_of_arg())),
    (
        "grant-revoke",
        "revoke a grant with a reason",
        (
            id_arg("grant_id"),
            text_arg("--reason", required=True),
            ("--revoked-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    (
        "grant-check",
        "check a grant against sections and log the outcome",
        (
            id_arg("grant_id"),
            text_arg("--sections", required=True),
            as_of_arg(),
            int_arg("--customer-id"),
        ),
    ),
    (
        "grant-expiring",
        "active grants expiring within a window",
        (as_of_arg(), int_arg("--within-days", default=30)),
    ),
    (
        "access-summary",
        "per-grant access log counts, unused grants included",
        (as_of_arg(), int_arg("--customer-id")),
    ),
    (
        "access-log",
        "portal access log rows, newest first",
        (
            int_arg("--grant-id"),
            int_arg("--customer-id"),
            ("--outcome", {"choices": ["allowed", "denied"]}),
        ),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("portal", "add"): bind(create_pack, required_dates=("first_due_on",)),
    ("portal", "list"): bind(list_packs),
    ("portal", "show"): bind(get_pack),
    ("portal", "due"): bind(due_packs, today_dates=("as_of",)),
    ("portal", "generate"): bind(generate_pack, required_dates=("generated_on",)),
    ("portal", "pause"): bind(pause_pack),
    ("portal", "resume"): bind(resume_pack),
    ("portal", "archive"): bind(archive_pack),
    ("portal", "grant-add"): bind(create_grant, required_dates=("valid_from", "valid_to")),
    ("portal", "grant-list"): bind(list_grants, today_dates=("as_of",)),
    ("portal", "grant-show"): bind(get_grant, today_dates=("as_of",)),
    ("portal", "grant-revoke"): bind(revoke_grant, required_dates=("revoked_on",)),
    ("portal", "grant-check"): bind(check_access, today_dates=("as_of",)),
    ("portal", "grant-expiring"): bind(expiring_grants, today_dates=("as_of",)),
    ("portal", "access-summary"): bind(access_summary, today_dates=("as_of",)),
    ("portal", "access-log"): bind(access_log),
}

register, register_reports, dispatch = cli_module(
    groups=(("portal", "customer portal packs (record only)", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
