"""CLI commands for settings: company profile and operator defaults."""

from __future__ import annotations

from typing import Any

from standfast.cli_args import CommandSpec, Handler, bind, cli_module
from standfast.settings import get_setting, list_settings, parse_setting_input, set_setting

_COMMANDS: tuple[CommandSpec, ...] = (
    ("list", "every setting with its effective value", ()),
    ("get", "one setting", (("key", {"help": "e.g. company.name"}),)),
    (
        "set",
        "store an override (audited)",
        (
            ("key", {}),
            ("value", {"help": "text, a whole number, or a decimal amount"}),
        ),
    ),
)


def _parsed_value(_db: Any, args: Any) -> Any:
    return parse_setting_input(args.key, args.value)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("settings", "list"): bind(list_settings),
    ("settings", "get"): bind(get_setting),
    ("settings", "set"): bind(set_setting, db_transforms={"value": _parsed_value}),
}

register, register_reports, dispatch = cli_module(
    groups=(("settings", "company profile and operator defaults", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)
