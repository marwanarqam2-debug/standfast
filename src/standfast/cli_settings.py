"""CLI commands for settings: company profile and operator defaults."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import NOT_HANDLED
from standfast.settings import (
    get_setting,
    list_settings,
    parse_setting_input,
    set_setting,
)
from standfast.store import Database


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    settings = sub.add_parser(
        "settings", help="company profile and operator defaults"
    ).add_subparsers(dest="subcommand", required=True)
    settings.add_parser("list", help="every setting with its effective value")
    get = settings.add_parser("get", help="one setting")
    get.add_argument("key", help="e.g. company.name or defaults.tax_rate_basis_points")
    set_cmd = settings.add_parser("set", help="store an override (audited)")
    set_cmd.add_argument("key")
    set_cmd.add_argument(
        "value", help="text, a whole number, or a decimal amount for money settings"
    )


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    if args.command != "settings":
        return NOT_HANDLED
    if args.subcommand == "list":
        return list_settings(db)
    if args.subcommand == "get":
        return get_setting(db, args.key)
    if args.subcommand == "set":
        return set_setting(
            db, actor=actor(args), key=args.key, value=parse_setting_input(args.key, args.value)
        )
    return NOT_HANDLED
