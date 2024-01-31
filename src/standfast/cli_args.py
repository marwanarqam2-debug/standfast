"""Shared CLI argument parsing helpers.

Every command group used to carry its own copy of "parse this optional
ISO date argument, or None" -- three identical ``_date`` helpers and
dozens of inline ``parse_date(x) if x else None`` expressions. They
live here now, so the optional-date rule (blank means absent, anything
present must be a real ISO date) is stated once.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.validate import parse_date

NOT_HANDLED = object()
"""Sentinel a command group's dispatch returns for other groups' commands.

One shared object: cli.py identity-checks it, so every group must
return this exact instance, not a private copy.
"""


def optional_date(value: str | None, field: str) -> date | None:
    """Parse an optional ISO date argument; ``None`` when absent."""
    return parse_date(value, field=field) if value else None


def date_or_today(value: str | None, field: str) -> date:
    """Parse an optional ISO date argument, defaulting to today."""
    return optional_date(value, field) or date.today()


Handler = Callable[[Any, Any, Callable[[Any], str]], Any]


def dispatch_table(
    table: dict[tuple[str, str | None], Handler],
    db: Any,
    args: Any,
    actor: Callable[[Any], str],
) -> Any:
    """Run the handler for ``(command, subcommand)`` or NOT_HANDLED.

    Command groups declare a table of ``(command, subcommand)`` to
    handler callables taking ``(db, args, actor)`` instead of nested
    if-chains; this is the one lookup they all share.
    """
    command = str(getattr(args, "command", ""))
    subcommand = getattr(args, "subcommand", None)
    subcommand = str(subcommand) if subcommand is not None else None
    handler = table.get((command, subcommand))
    if handler is None:
        return NOT_HANDLED
    return handler(db, args, actor)


def make_dispatch(
    table: dict[tuple[str, str | None], Handler],
) -> Callable[[Any, Any, Callable[[Any], str]], Any]:
    """Build a registry module's ``dispatch`` from its handler table."""

    def dispatch(db: Any, args: Any, actor: Callable[[Any], str]) -> Any:
        return dispatch_table(table, db, args, actor)

    return dispatch


# Declarative command registration: a group is data, not a page of
# add_parser/add_argument calls. Each command is
# ``(name, help, ((argument, kwargs), ...))``.
CommandSpec = tuple[str, str, tuple[tuple[str, dict[str, Any]], ...]]


def _add_command(parent: Any, spec: CommandSpec) -> None:
    name, help_text, arguments = spec
    parser = parent.add_parser(name, help=help_text)
    for argument, kwargs in arguments:
        parser.add_argument(argument, **kwargs)


def add_group(sub: Any, group: str, help_text: str, commands: tuple[CommandSpec, ...]) -> None:
    """Register one command group from its declarative spec."""
    parent = sub.add_parser(group, help=help_text).add_subparsers(dest="subcommand", required=True)
    for spec in commands:
        _add_command(parent, spec)


def add_reports(report: Any, commands: tuple[CommandSpec, ...]) -> None:
    """Register report subcommands from declarative specs."""
    for spec in commands:
        _add_command(report, spec)


# Shared argument specs: the same id/date/reason arguments recur in
# every command group; stating them once keeps help text identical.
ArgSpec = tuple[str, dict[str, Any]]


def id_arg(name: str) -> ArgSpec:
    """A positional integer id argument."""
    return (name, {"type": int})


def int_arg(name: str, *, required: bool = False, default: int | None = None) -> ArgSpec:
    kwargs: dict[str, Any] = {"type": int}
    if required:
        kwargs["required"] = True
    if default is not None:
        kwargs["default"] = default
    return (name, kwargs)


def text_arg(name: str, *, required: bool = False, help_text: str | None = None) -> ArgSpec:
    kwargs: dict[str, Any] = {}
    if required:
        kwargs["required"] = True
    if help_text is not None:
        kwargs["help"] = help_text
    return (name, kwargs)


def as_of_arg() -> ArgSpec:
    return ("--as-of", {"help": "ISO date (default: today)"})


def reason_arg() -> ArgSpec:
    return ("--reason", {"required": True})
