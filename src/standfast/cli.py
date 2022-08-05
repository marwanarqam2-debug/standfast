"""The Standfast command line: parse, call a service, format the answer.

The CLI is deliberately thin. All rules live in the domain services; this
module only turns arguments into service calls and results into text or
JSON. Exit codes follow the contract in :mod:`standfast.errors`: 0
answered, 1 negative/partial answer, 2 unusable input or environment.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

from standfast import __version__
from standfast.analytics.core import audit_trail, hire_summary
from standfast.cli_format import emit
from standfast.cli_registry import CLI_MODULES
from standfast.errors import StandfastError, ValidationError
from standfast.health import health_check
from standfast.hires import overdue_hires
from standfast.logsetup import configure_logging, get_logger
from standfast.store import Database
from standfast.validate import parse_date

DEFAULT_DB = "standfast.db"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="standfast",
        description="Scaffolding hire and erection operations.",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("STANDFAST_DB", DEFAULT_DB),
        help="database path (default: %(default)s)",
    )
    parser.add_argument(
        "--actor",
        default=os.environ.get("STANDFAST_ACTOR"),
        help="who is making changes; required for mutations",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument("--version", action="version", version=f"standfast {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the database and apply migrations")
    sub.add_parser(
        "health", help="report database, schema and version status (exit 2 if unhealthy)"
    )

    for module in CLI_MODULES:
        module.register(sub)

    report = sub.add_parser("report", help="operational reports").add_subparsers(
        dest="subcommand", required=True
    )
    overdue = report.add_parser("overdue", help="on-hire hires past their expected end")
    overdue.add_argument("--as-of", help="ISO date (default: today)")
    report.add_parser("summary", help="hire counts by status and units out")
    jobs_overdue = report.add_parser("jobs-overdue", help="live jobs past their scheduled date")
    jobs_overdue.add_argument("--as-of", help="ISO date (default: today)")
    for module in CLI_MODULES:
        register_reports = getattr(module, "register_reports", None)
        if register_reports is not None:
            register_reports(report)

    audit = sub.add_parser("audit", help="the audit trail").add_subparsers(
        dest="subcommand", required=True
    )
    listing = audit.add_parser("list", help="most recent audit entries")
    listing.add_argument("--entity-type")
    listing.add_argument("--entity-id", type=int)
    listing.add_argument("--limit", type=int, default=50)

    return parser


def _actor(args: argparse.Namespace) -> str:
    if not args.actor:
        raise ValidationError(
            "an actor is required for every change (use --actor)", code="actor_required"
        )
    return str(args.actor)


def run(args: argparse.Namespace) -> Any:
    db = Database(args.db)
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "init":
        version = db.initialise()
        return {"database": str(db.path), "schema_version": version}

    if command == "health":
        return health_check(db)

    for module in CLI_MODULES:
        handled = module.dispatch(db, args, _actor)
        if handled is not module.NOT_HANDLED:
            return handled

    if command == "report":
        if subcommand == "overdue":
            as_of = parse_date(args.as_of, field="as-of date") if args.as_of else date.today()
            return overdue_hires(db, as_of=as_of)
        if subcommand == "summary":
            return hire_summary(db)

    if command == "audit" and subcommand == "list":
        if args.limit <= 0:
            raise ValidationError("limit must be positive", code="int_not_positive")
        return audit_trail(
            db, entity_type=args.entity_type, entity_id=args.entity_id, limit=args.limit
        )

    raise ValidationError(f"unknown command: {command} {subcommand}", code="command_unknown")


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
