"""CLI commands for scaffold tags (green/amber/red)."""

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
from standfast.scaffold_tags import (
    TAG_KINDS,
    TAG_STATUSES,
    create_tag,
    get_tag,
    list_tags,
    reassess_all_tags,
    reassess_tag,
    retire_tag,
    tag_report,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "hang a tag on a hire structure (colour derived from inspections)",
        (
            int_arg("--hire-id", required=True),
            text_arg("--label", required=True),
            ("--issued-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    (
        "list",
        "list scaffold tags, red first",
        (
            ("--status", {"choices": list(TAG_STATUSES)}),
            ("--kind", {"choices": list(TAG_KINDS)}),
            int_arg("--hire-id"),
            int_arg("--site-id"),
        ),
    ),
    ("show", "show one tag with assessment history", (id_arg("tag_id"),)),
    (
        "reassess",
        "re-derive one tag's colour on a date",
        (id_arg("tag_id"), as_of_arg()),
    ),
    ("reassess-all", "reassess every active tag", (as_of_arg(),)),
    (
        "retire",
        "take a tag down (structure dismantled)",
        (
            id_arg("tag_id"),
            ("--retired-on", {"required": True, "help": "ISO date"}),
            text_arg("--reason"),
        ),
    ),
    ("report", "active tags by colour, red tags named", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("scaffold-tag", "add"): bind(create_tag, required_dates=("issued_on",)),
    ("scaffold-tag", "list"): bind(list_tags),
    ("scaffold-tag", "show"): bind(get_tag),
    ("scaffold-tag", "reassess"): bind(reassess_tag, today_dates=("as_of",)),
    ("scaffold-tag", "reassess-all"): bind(reassess_all_tags, today_dates=("as_of",)),
    ("scaffold-tag", "retire"): bind(retire_tag, required_dates=("retired_on",)),
    ("scaffold-tag", "report"): bind(tag_report, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("scaffold-tag", "scaffold tags (green/amber/red)", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
