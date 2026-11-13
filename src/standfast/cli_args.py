"""Shared CLI argument parsing helpers.

Every command group used to carry its own copy of "parse this optional
ISO date argument, or None" -- three identical ``_date`` helpers and
dozens of inline ``parse_date(x) if x else None`` expressions. They
live here now, so the optional-date rule (blank means absent, anything
present must be a real ISO date) is stated once. Money arguments get
the same treatment: ``bind`` parses decimal money strings to integer
cents, so handler tables stop restating ``parse_money`` per lambda.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from inspect import signature
from typing import Any

from standfast.dates import parse_datetime
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.settings import (
    default_payment_terms_days,
    default_tax_rate_basis_points,
)
from standfast.validate import parse_date

NOT_HANDLED = object()
"""Sentinel a command group's dispatch returns for other groups' commands.

One shared object: cli.py identity-checks it, so every group must
return this exact instance, not a private copy.
"""


def optional_date(value: str | None, field: str) -> date | None:
    """Parse an optional ISO date argument; ``None`` when absent."""
    return parse_date(value, field=field) if value else None


def tax_rate_from_args(db: Any, args: Any) -> int:
    """Explicit ``--tax-rate-bp`` wins; else the configured default.

    A ``db_transforms`` value for ``bind``: quote, invoice and
    purchase-order creation all snapshot the same rule.
    """
    if args.tax_rate_bp is not None:
        return int(args.tax_rate_bp)
    return default_tax_rate_basis_points(db)


def payment_terms_from_args(db: Any, args: Any) -> int:
    """Explicit ``--payment-terms-days`` wins; else the default."""
    if args.payment_terms_days is not None:
        return int(args.payment_terms_days)
    return default_payment_terms_days(db)


def date_or_today(value: str | None, field: str) -> date:
    """Parse an optional ISO date argument, defaulting to today."""
    return optional_date(value, field) or date.today()


def optional_datetime(value: str | None, field: str) -> datetime | None:
    """Parse an optional ISO datetime argument; ``None`` when absent."""
    return parse_datetime(value, field=field) if value else None


def datetime_or_now(value: str | None, field: str) -> datetime:
    """Parse an optional ISO datetime argument, defaulting to now."""
    return optional_datetime(value, field) or datetime.now().replace(second=0, microsecond=0)


def json_object(value: str) -> dict[str, Any]:
    """Parse a JSON-object argument; anything else is refused.

    A ``transforms`` value for ``bind``: the manual queue command
    used to carry its own handler only to parse ``--variables``.
    """
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"--variables is not valid JSON: {exc}", code="variables_json_invalid"
        ) from exc
    if not isinstance(parsed, dict):
        raise ValidationError("--variables must be a JSON object", code="variables_json_invalid")
    return parsed


def optional_money(value: str | None, field: str) -> int | None:
    """Parse an optional decimal money argument to cents; None if absent."""
    return parse_money(value, field=field) if value is not None else None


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


def bind(
    func: Callable[..., Any],
    *,
    dates: tuple[str, ...] = (),
    required_dates: tuple[str, ...] = (),
    today_dates: tuple[str, ...] = (),
    year_start_dates: tuple[str, ...] = (),
    money: tuple[str, ...] = (),
    optional_money_params: tuple[str, ...] = (),
    datetimes: tuple[str, ...] = (),
    now_datetimes: tuple[str, ...] = (),
    rename: dict[str, str] | None = None,
    consts: dict[str, Any] | None = None,
    transforms: dict[str, Callable[[Any], Any]] | None = None,
    db_transforms: dict[str, Callable[[Any, Any], Any]] | None = None,
    pass_db: bool = True,
) -> Handler:
    """Bind a domain function to CLI args by parameter name.

    Handler tables were hundreds of lambdas restating
    ``func(db, actor=actor(args), x=args.x, when=optional_date(...))``.
    The binding rule is stated once here: parameters after ``db``
    take the same-named argument, ``actor`` takes the actor
    callable's result, ``dates``/``required_dates``/``today_dates`` parse ISO date
    arguments, ``money``/``optional_money_params`` parse decimal
    money strings to integer cents, ``rename`` maps a parameter to a
    differently named argument, ``consts`` supplies fixed values, and
    ``transforms`` runs a stated parser over an argument (the
    ``SKU:QTY`` line lists) and ``db_transforms`` computes a
    parameter from the database and arguments together (a tariff
    defaulted from settings). ``year_start_dates`` default to
    1 January, the analytics range rule. ``pass_db=False`` binds a
    function that takes no database at all. A parameter
    with a default and no matching argument keeps its default.

    The unambiguous cases are inferred from the signature instead
    of restated per handler: a ``date | None`` parameter parses an
    optional ISO date, ``datetime | None`` an optional ISO
    datetime, and a ``*_cents`` parameter whose argument arrives
    as a string parses decimal money to integer cents (an integer
    argument -- a ``--amount-cents`` flag -- passes through, and
    ``None`` stays ``None``). The explicit tuples remain for the
    cases a signature cannot state: required vs today-defaulted
    dates, year-start ranges, now-defaulted datetimes, and the
    rare non-optional date behind an optional argument.
    """
    parameters = list(signature(func).parameters.values())[1 if pass_db else 0 :]
    renames = rename or {}
    constants = consts or {}
    parsers = transforms or {}
    db_parsers = db_transforms or {}

    def handler(db: Any, args: Any, actor: Callable[[Any], str]) -> Any:
        kwargs: dict[str, Any] = {}
        for parameter in parameters:
            name = parameter.name
            if name in db_parsers:
                kwargs[name] = db_parsers[name](db, args)
            elif name in constants:
                kwargs[name] = constants[name]
            elif name == "actor":
                kwargs[name] = actor(args)
            elif hasattr(args, renames.get(name, name)):
                value = getattr(args, renames.get(name, name))
                if name in dates:
                    value = optional_date(value, name.replace("_", " "))
                elif name in required_dates:
                    value = parse_date(value, field=name.replace("_", " "))
                elif name in today_dates:
                    value = date_or_today(value, name.replace("_", " "))
                elif name in year_start_dates:
                    value = optional_date(value, name.replace("_", " ")) or date(
                        date.today().year, 1, 1
                    )
                elif name in datetimes:
                    value = optional_datetime(value, name.replace("_", " "))
                elif name in now_datetimes:
                    value = datetime_or_now(value, name.replace("_", " "))
                elif name in money:
                    value = parse_money(value, field=name.removesuffix("_cents").replace("_", " "))
                elif name in optional_money_params:
                    value = optional_money(value, name.removesuffix("_cents").replace("_", " "))
                elif name in parsers:
                    value = parsers[name](value)
                elif str(parameter.annotation).replace(" ", "") == "date|None":
                    value = optional_date(value, name.replace("_", " "))
                elif str(parameter.annotation).replace(" ", "") == "datetime|None":
                    value = optional_datetime(value, name.replace("_", " "))
                elif "_cents" in name and isinstance(value, str):
                    value = parse_money(value, field=name.removesuffix("_cents").replace("_", " "))
                kwargs[name] = value
            elif parameter.default is parameter.empty:
                raise AttributeError(f"{func.__name__} parameter {name!r} has no CLI argument")
        return func(db, **kwargs) if pass_db else func(**kwargs)

    return handler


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

# The date argument kwargs every group restated as its own _DATE
# dict, with three spellings of the same help text. One optional
# and one required form, stated once; callers spread them to add
# a dest or override required, exactly as they spread _DATE.
DATE_KWARGS: dict[str, Any] = {"help": "ISO date YYYY-MM-DD"}
REQUIRED_DATE_KWARGS: dict[str, Any] = {"required": True, "help": "ISO date YYYY-MM-DD"}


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


# A registry module is data: its groups, its reports, its handlers.
# ``cli_module`` builds the three callables the registry expects so
# each module states that data once instead of repeating the same
# register/register_reports/dispatch boilerplate.
GroupSpec = tuple[str, str, tuple[CommandSpec, ...]]


def cli_module(
    *,
    groups: tuple[GroupSpec, ...],
    reports: tuple[CommandSpec, ...] | None,
    handlers: dict[tuple[str, str | None], Handler],
    standalone: tuple[CommandSpec, ...] = (),
) -> tuple[Callable[[Any], None], Callable[[Any], None], Handler]:
    """Build (register, register_reports, dispatch) from module data.

    ``standalone`` commands register at the top level without
    subcommands (the ``metrics`` snapshot is the one example).
    """

    def register(sub: Any) -> None:
        for group, help_text, commands in groups:
            add_group(sub, group, help_text, commands)
        for spec in standalone:
            _add_command(sub, spec)

    def register_reports(report: Any) -> None:
        if reports is not None:
            add_reports(report, reports)

    return register, register_reports, make_dispatch(handlers)
