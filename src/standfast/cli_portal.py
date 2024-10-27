"""CLI commands for customer portal packs (record only)."""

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
        (id_arg("pack_id"), ("--generated-on", {"required": True, "help": "ISO date"})),
    ),
    ("pause", "pause a pack", (id_arg("pack_id"),)),
    ("resume", "resume a paused pack", (id_arg("pack_id"),)),
    ("archive", "archive a pack", (id_arg("pack_id"),)),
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
}

register, register_reports, dispatch = cli_module(
    groups=(("portal", "customer portal packs (record only)", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
