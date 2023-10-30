"""CLI commands for KPI snapshots, thresholds and alerts."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
    optional_date,
)
from standfast.kpi import capture_snapshot, get_snapshot, list_kpi_definitions, list_snapshots
from standfast.kpi_reports import (
    clear_threshold,
    kpi_alerts,
    kpi_trend,
    list_thresholds,
    set_threshold,
)
from standfast.store import Database, Row

_AS_OF = ("--as-of", {"dest": "as_of", "help": "ISO date (default: today/latest)"})
_CAPTURE_ARGS = (_AS_OF, ("--replace", {"action": "store_true"}))
_TREND_ARGS = (
    ("--from", {"dest": "from_date"}),
    ("--to", {"dest": "to_date"}),
    ("--key", {"action": "append", "dest": "keys", "help": "KPI key (repeatable)"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    ("definitions", "list KPI keys, units and meanings", ()),
    ("capture", "freeze today's headline KPIs (idempotent per day)", _CAPTURE_ARGS),
    ("capture-all", "capture every registered KPI in one snapshot", _CAPTURE_ARGS),
    (
        "list",
        "list captured snapshot days",
        (("--from", {"dest": "from_date"}), ("--to", {"dest": "to_date"})),
    ),
    ("show", "show one snapshot (latest by default)", (_AS_OF,)),
    ("trend", "per-KPI series with first/last/delta", _TREND_ARGS),
    (
        "threshold-set",
        "set a KPI floor and/or ceiling",
        (
            ("kpi_key", {}),
            ("--min", {"type": int, "dest": "min_value"}),
            ("--max", {"type": int, "dest": "max_value"}),
        ),
    ),
    ("threshold-clear", "remove a KPI threshold", (("kpi_key", {}),)),
    ("thresholds", "list KPI thresholds", ()),
    ("alerts", "threshold breaches in a snapshot (exit 1 on breach)", (_AS_OF,)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("kpi-trend", "KPI trend over captured snapshots", _TREND_ARGS),
    ("kpi-alerts", "KPI threshold alerts (exit 1 on breach)", (_AS_OF,)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "kpi", "KPI snapshots and thresholds", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _capture(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Row:
    return capture_snapshot(
        db, actor=actor(args), as_of=date_or_today(args.as_of, "as-of"), replace=args.replace
    )


def _trend(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Row:
    return kpi_trend(
        db,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
        keys=args.keys,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("kpi", "definitions"): lambda db, args, actor: list_kpi_definitions(),
    ("kpi", "capture"): _capture,
    ("kpi", "capture-all"): _capture,
    ("kpi", "list"): lambda db, args, actor: list_snapshots(
        db,
        from_date=optional_date(args.from_date, "from"),
        to_date=optional_date(args.to_date, "to"),
    ),
    ("kpi", "show"): lambda db, args, actor: get_snapshot(
        db, as_of=optional_date(args.as_of, "as-of")
    ),
    ("kpi", "trend"): _trend,
    ("kpi", "threshold-set"): lambda db, args, actor: set_threshold(
        db,
        actor=actor(args),
        kpi_key=args.kpi_key,
        min_value=args.min_value,
        max_value=args.max_value,
    ),
    ("kpi", "threshold-clear"): lambda db, args, actor: clear_threshold(
        db, actor=actor(args), kpi_key=args.kpi_key
    ),
    ("kpi", "thresholds"): lambda db, args, actor: list_thresholds(db),
    ("kpi", "alerts"): lambda db, args, actor: kpi_alerts(
        db, as_of=optional_date(args.as_of, "as-of")
    ),
    ("report", "kpi-trend"): _trend,
    ("report", "kpi-alerts"): lambda db, args, actor: kpi_alerts(
        db, as_of=optional_date(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
