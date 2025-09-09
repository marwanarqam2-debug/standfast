"""The Standfast command line: parse, call a service, format the answer.

The CLI is deliberately thin. All rules live in the domain services; this
module only turns arguments into service calls and results into text or
JSON. Exit codes follow the contract in :mod:`standfast.errors`: 0
answered, 1 negative/partial answer, 2 unusable input or environment.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

from standfast import __version__
from standfast.cli_args import NOT_HANDLED
from standfast.cli_format import emit
from standfast.cli_registry import CLI_MODULES
from standfast.errors import StandfastError, ValidationError
from standfast.logsetup import configure_logging, get_logger
from standfast.store import Database

DEFAULT_DB = "standfast.db"


def build_parser() -> argparse.ArgumentParser:
    """The command parser, built once per environment-default pair.

    Registering every command group costs a third of a second, and
    ``main`` runs per invocation -- in the exhaustive help test that
    was 936 rebuilds for 936 leaf commands, minutes of pure parser
    construction. The tree only depends on the two environment
    defaults, so it is cached on exactly those: change
    ``STANDFAST_DB`` or ``STANDFAST_ACTOR`` and the next call builds
    a parser with the new defaults. ``argparse`` parsers are safe to
    reuse across ``parse_args`` calls (each call gets a fresh
    namespace); nothing here mutates the parser after building it.
    """
    return _build_parser(
        os.environ.get("STANDFAST_DB", DEFAULT_DB),
        os.environ.get("STANDFAST_ACTOR"),
    )


@functools.lru_cache(maxsize=8)
def _build_parser(db_default: str, actor_default: str | None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="standfast",
        description="Scaffolding hire and erection operations.",
    )
    parser.add_argument(
        "--db",
        default=db_default,
        help="database path (default: %(default)s)",
    )
    parser.add_argument(
        "--actor",
        default=actor_default,
        help="who is making changes; required for mutations",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument("--version", action="version", version=f"standfast {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    for module in CLI_MODULES:
        module.register(sub)

    report = sub.add_parser("report", help="operational reports").add_subparsers(
        dest="subcommand", required=True
    )
    for module in CLI_MODULES:
        register_reports = getattr(module, "register_reports", None)
        if register_reports is not None:
            register_reports(report)

    return parser


def _actor(args: argparse.Namespace) -> str:
    if not args.actor:
        raise ValidationError(
            "an actor is required for every change (use --actor)", code="actor_required"
        )
    return str(args.actor)


def run(args: argparse.Namespace) -> Any:
    """Dispatch to the first registry module that handles the command."""
    db = Database(args.db)
    for module in CLI_MODULES:
        handled = module.dispatch(db, args, _actor)
        if handled is not NOT_HANDLED:
            return handled
    raise ValidationError(
        f"unknown command: {args.command} {getattr(args, 'subcommand', None)}",
        code="command_unknown",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        configure_logging()
    except StandfastError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return exc.exit_code
    logger = get_logger("cli")
    try:
        payload = run(args)
    except StandfastError as exc:
        logger.info(
            "command failed",
            extra={
                "command": args.command,
                "subcommand": getattr(args, "subcommand", None),
                "actor": args.actor,
                "error_code": exc.code,
            },
        )
        if args.json:
            print(json.dumps({"error": exc.as_dict()}, sort_keys=True), file=sys.stderr)
        else:
            print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return exc.exit_code
    logger.info(
        "command completed",
        extra={
            "command": args.command,
            "subcommand": getattr(args, "subcommand", None),
            "actor": args.actor,
        },
    )
    emit(payload, as_json=args.json)
    # Reports that are themselves a negative or partial answer (an
    # import with failed rows, a failed backup verification) carry
    # their exit code in the payload; see docs/data.md.
    if isinstance(payload, dict) and isinstance(payload.get("exit_code"), int):
        return int(payload["exit_code"])
    if args.command == "health" and isinstance(payload, dict) and payload["status"] != "ok":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
