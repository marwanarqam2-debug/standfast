"""CLI commands for crew rostering."""

from __future__ import annotations

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.roster import (
    PERIOD_STATUSES,
    apply_rotation,
    archive_period,
    assign_day,
    create_pattern,
    create_period,
    get_period,
    list_patterns,
    list_periods,
    publish_period,
    remove_assignment,
    retire_pattern,
)
from standfast.roster_reports import roster_conflicts, roster_fairness, validate_period

_PERIOD = id_arg("period_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "pattern-create",
        "create a shift pattern",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            text_arg("--start-time", required=True),
            text_arg("--end-time", required=True),
            int_arg("--break-minutes", default=0),
        ),
    ),
    (
        "patterns",
        "list shift patterns with working minutes",
        (("--status", {"choices": ["active", "retired"]}),),
    ),
    ("pattern-retire", "retire a shift pattern", (id_arg("pattern_id"),)),
    (
        "period-create",
        "create a draft roster period",
        (
            text_arg("--name", required=True),
            ("--starts-on", REQUIRED_DATE_KWARGS),
            ("--ends-on", REQUIRED_DATE_KWARGS),
            text_arg("--notes"),
        ),
    ),
    (
        "periods",
        "list roster periods",
        (("--status", {"choices": list(PERIOD_STATUSES)}),),
    ),
    ("show", "show a period with assignments", (_PERIOD,)),
    (
        "assign",
        "assign a member a work pattern or a rest day",
        (
            _PERIOD,
            int_arg("--member-id", required=True),
            ("--work-date", REQUIRED_DATE_KWARGS),
            int_arg("--pattern-id"),
            ("--rest", {"action": "store_true"}),
            text_arg("--notes"),
        ),
    ),
    ("unassign", "remove an assignment from a draft period", (id_arg("assignment_id"),)),
    (
        "rotation",
        "fill a member's days from a work/rest cycle",
        (
            _PERIOD,
            int_arg("--member-id", required=True),
            int_arg("--pattern-id", required=True),
            ("--starts-on", REQUIRED_DATE_KWARGS),
            int_arg("--work-days", required=True),
            int_arg("--rest-days", required=True),
            int_arg("--cycles", default=1),
        ),
    ),
    ("validate", "check rest rules for a period", (_PERIOD,)),
    ("conflicts", "roster versus jobs and approved leave", (_PERIOD,)),
    ("fairness", "hours distribution across rostered members", (_PERIOD,)),
    (
        "publish",
        "publish a draft period (segregated, rest-rule checked)",
        (_PERIOD, ("--published-on", REQUIRED_DATE_KWARGS)),
    ),
    ("archive", "archive a period", (_PERIOD, ("--archived-on", REQUIRED_DATE_KWARGS))),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("roster", "pattern-create"): bind(create_pattern),
    ("roster", "patterns"): bind(list_patterns),
    ("roster", "pattern-retire"): bind(retire_pattern),
    ("roster", "period-create"): bind(create_period, required_dates=("starts_on", "ends_on")),
    ("roster", "periods"): bind(list_periods),
    ("roster", "show"): bind(get_period),
    ("roster", "assign"): bind(assign_day, required_dates=("work_date",)),
    ("roster", "unassign"): bind(remove_assignment),
    ("roster", "rotation"): bind(apply_rotation, required_dates=("starts_on",)),
    ("roster", "validate"): bind(validate_period),
    ("roster", "conflicts"): bind(roster_conflicts),
    ("roster", "fairness"): bind(roster_fairness),
    ("roster", "publish"): bind(publish_period, required_dates=("published_on",)),
    ("roster", "archive"): bind(archive_period, required_dates=("archived_on",)),
    ("report", "roster-fairness"): bind(roster_fairness),
    ("report", "roster-conflicts"): bind(roster_conflicts),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("roster-fairness", "hours distribution for a roster period", (_PERIOD,)),
    ("roster-conflicts", "roster versus jobs and leave", (_PERIOD,)),
)

register, register_reports, dispatch = cli_module(
    groups=(("roster", "crew rostering", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
