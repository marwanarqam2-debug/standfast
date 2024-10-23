"""System CLI commands: init, health, core reports, audit trail.

These used to be special cases hard-coded in :mod:`standfast.cli`
around the registry loop. They are a registry module like every
other command group now, so ``cli.run`` is a pure dispatch loop and
adding a command group never touches the parser core.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.analytics.core import audit_trail, hire_summary
from standfast.audit_analytics import (
    actor_activity,
    audit_summary,
    dormant_report,
    entity_heatmap,
    segregation_report,
)
from standfast.cli_args import NOT_HANDLED, date_or_today, optional_date
from standfast.doctor import doctor_report
from standfast.errors import ValidationError
from standfast.health import health_check
from standfast.hires import overdue_hires
from standfast.store import Database


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    sub.add_parser("init", help="create the database and apply migrations")
    sub.add_parser(
        "health", help="report database, schema and version status (exit 2 if unhealthy)"
    )
    audit = sub.add_parser("audit", help="the audit trail").add_subparsers(
        dest="subcommand", required=True
    )
    listing = audit.add_parser("list", help="most recent audit entries")
    listing.add_argument("--entity-type")
    listing.add_argument("--entity-id", type=int)
    listing.add_argument("--actor")
    listing.add_argument("--action")
    listing.add_argument("--since", help="ISO date, inclusive")
    listing.add_argument("--until", help="ISO date, inclusive")
    listing.add_argument("--limit", type=int, default=50)
    for name, help_text in (
        ("actors", "mutations per actor with share of the whole"),
        ("heatmap", "mutations per entity type per day"),
    ):
        ranged = audit.add_parser(name, help=help_text)
        ranged.add_argument("--since", help="ISO date, inclusive")
        ranged.add_argument("--until", help="ISO date, inclusive")
    audit.add_parser("segregation", help="same actor on both sides of a segregated pair")
    dormant = audit.add_parser("dormant", help="actors, customers and components gone quiet")
    dormant.add_argument("--as-of", help="ISO date (default: today)")
    dormant.add_argument("--days", type=int, default=90)
    summary = audit.add_parser("summary", help="headline audit numbers")
    summary.add_argument("--as-of", help="ISO date (default: today)")
    sub.add_parser("doctor", help="deep consistency checks (exit 1 on problems, 2 if unusable)")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    overdue = report.add_parser("overdue", help="on-hire hires past their expected end")
    overdue.add_argument("--as-of", help="ISO date (default: today)")
    report.add_parser("summary", help="hire counts by status and units out")
    jobs_overdue = report.add_parser("jobs-overdue", help="live jobs past their scheduled date")
    jobs_overdue.add_argument("--as-of", help="ISO date (default: today)")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    del actor  # system commands are reads (init creates the file itself)
    command, subcommand = args.command, getattr(args, "subcommand", None)
    if command == "init":
        return {"database": str(db.path), "schema_version": db.initialise()}
    if command == "health":
        return health_check(db)
    if command == "doctor":
        return doctor_report(db)
    if command == "report" and subcommand == "overdue":
        return overdue_hires(db, as_of=date_or_today(args.as_of, "as-of date"))
    if command == "report" and subcommand == "summary":
        return hire_summary(db)
    if command == "audit" and subcommand == "list":
        if args.limit <= 0:
            raise ValidationError("limit must be positive", code="int_not_positive")
        return audit_trail(
            db,
            entity_type=args.entity_type,
            entity_id=args.entity_id,
            actor=args.actor,
            action=args.action,
            since=args.since,
            until=args.until,
            limit=args.limit,
        )
    if command == "audit" and subcommand in ("actors", "heatmap"):
        ranged = actor_activity if subcommand == "actors" else entity_heatmap
        return ranged(
            db,
            since=optional_date(args.since, "since date"),
            until=optional_date(args.until, "until date"),
        )
    if command == "audit" and subcommand == "segregation":
        return segregation_report(db)
    if command == "audit" and subcommand == "dormant":
        return dormant_report(db, as_of=date_or_today(args.as_of, "as-of date"), days=args.days)
    if command == "audit" and subcommand == "summary":
        return audit_summary(db, as_of=date_or_today(args.as_of, "as-of date"))
    return NOT_HANDLED
