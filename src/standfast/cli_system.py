"""System CLI commands: init, health, core reports, audit trail.

These used to be special cases hard-coded in :mod:`standfast.cli`
around the registry loop. They are a registry module like every
other command group now, so ``cli.run`` is a pure dispatch loop and
adding a command group never touches the parser core.
"""

from __future__ import annotations

from typing import Any

from standfast.analytics.core import audit_trail, hire_summary
from standfast.audit_analytics import (
    actor_activity,
    audit_summary,
    dormant_report,
    entity_heatmap,
    segregation_report,
)
from standfast.cli_args import CommandSpec, Handler, as_of_arg, bind, cli_module, int_arg, text_arg
from standfast.doctor import doctor_report
from standfast.errors import ValidationError
from standfast.health import health_check
from standfast.hires import overdue_hires

_RANGE = (
    ("--since", {"help": "ISO date, inclusive"}),
    ("--until", {"help": "ISO date, inclusive"}),
)

_AUDIT_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "list",
        "most recent audit entries",
        (
            text_arg("--entity-type"),
            int_arg("--entity-id"),
            text_arg("--actor"),
            text_arg("--action"),
            *_RANGE,
            int_arg("--limit", default=50),
        ),
    ),
    ("actors", "mutations per actor with share of the whole", _RANGE),
    ("heatmap", "mutations per entity type per day", _RANGE),
    ("segregation", "same actor on both sides of a segregated pair", ()),
    (
        "dormant",
        "actors, customers and components gone quiet",
        (as_of_arg(), int_arg("--days", default=90)),
    ),
    ("summary", "headline audit numbers", (as_of_arg(),)),
)

_STANDALONE: tuple[CommandSpec, ...] = (
    ("init", "create the database and apply migrations", ()),
    ("health", "report database, schema and version status (exit 2 if unhealthy)", ()),
    ("doctor", "deep consistency checks (exit 1 on problems, 2 if unusable)", ()),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("overdue", "on-hire hires past their expected end", (as_of_arg(),)),
    ("summary", "hire counts by status and units out", ()),
    # Handler lives in cli_ops with the other job reports; the
    # registration stays here with the core reports.
    ("jobs-overdue", "live jobs past their scheduled date", (as_of_arg(),)),
)


def _init(db: Any, _args: Any, _actor: Any) -> Any:
    return {"database": str(db.path), "schema_version": db.initialise()}


def _audit_list(db: Any, args: Any, _actor: Any) -> Any:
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


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("init", None): _init,
    ("health", None): bind(health_check),
    ("doctor", None): bind(doctor_report),
    ("report", "overdue"): bind(overdue_hires, today_dates=("as_of",)),
    ("report", "summary"): bind(hire_summary),
    ("audit", "list"): _audit_list,
    ("audit", "actors"): bind(actor_activity, dates=("since", "until")),
    ("audit", "heatmap"): bind(entity_heatmap, dates=("since", "until")),
    ("audit", "segregation"): bind(segregation_report),
    ("audit", "dormant"): bind(dormant_report, today_dates=("as_of",)),
    ("audit", "summary"): bind(audit_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("audit", "the audit trail", _AUDIT_COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
    standalone=_STANDALONE,
)
