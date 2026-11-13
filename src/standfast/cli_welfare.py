"""CLI commands for crew welfare checks and the near-miss log."""

from __future__ import annotations

from standfast.cli_args import (
    DATE_KWARGS,
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.welfare import (
    ACTION_KINDS,
    FATIGUE_BANDS,
    NEAR_MISS_CATEGORIES,
    NEAR_MISS_SEVERITIES,
    NEAR_MISS_STATUSES,
    WELFARE_STATUSES,
    add_welfare_action,
    cancel_welfare_action,
    cancel_welfare_check,
    complete_welfare_action,
    complete_welfare_check,
    get_welfare_check,
    list_welfare_checks,
    run_welfare_check,
)
from standfast.welfare_near_miss import (
    get_near_miss,
    list_near_misses,
    log_near_miss,
    review_near_miss,
)
from standfast.welfare_reports import welfare_summary

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "check",
        "snapshot a member's fatigue window and derive the band",
        (
            int_arg("--member-id", required=True),
            as_of_arg(),
            int_arg("--window-days", default=28),
            ("--findings", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list welfare checks",
        (
            ("--status", {"choices": list(WELFARE_STATUSES)}),
            ("--band", {"choices": list(FATIGUE_BANDS)}),
            int_arg("--member-id"),
        ),
    ),
    ("show", "show one welfare check with its actions", (id_arg("check_id"),)),
    (
        "complete",
        "complete a check, segregated from the checker",
        (id_arg("check_id"), ("--completed-on", DATE_KWARGS)),
    ),
    ("cancel", "cancel an open check with a reason", (id_arg("check_id"), reason_arg())),
    (
        "action-add",
        "raise an action on an open check",
        (
            int_arg("--check-id", required=True),
            ("--kind", {"required": True, "choices": list(ACTION_KINDS)}),
            text_arg("--description", required=True),
            text_arg("--owner", required=True),
            ("--due-on", {**DATE_KWARGS, "required": True}),
        ),
    ),
    (
        "action-done",
        "mark an action done with evidence, segregated from its raiser",
        (
            id_arg("action_id"),
            text_arg("--evidence", required=True),
            ("--completed-on", DATE_KWARGS),
        ),
    ),
    (
        "action-cancel",
        "cancel an open action with a reason",
        (id_arg("action_id"), reason_arg()),
    ),
)

_NEAR_MISS: tuple[CommandSpec, ...] = (
    (
        "log",
        "log a near miss for segregated review",
        (
            ("--occurred-on", {**DATE_KWARGS, "required": True}),
            ("--category", {"required": True, "choices": list(NEAR_MISS_CATEGORIES)}),
            ("--severity", {"required": True, "choices": list(NEAR_MISS_SEVERITIES)}),
            text_arg("--description", required=True),
            int_arg("--site-id"),
            int_arg("--member-id"),
            int_arg("--welfare-check-id"),
            ("--immediate-action", {}),
        ),
    ),
    (
        "list",
        "list near misses",
        (
            ("--status", {"choices": list(NEAR_MISS_STATUSES)}),
            ("--severity", {"choices": list(NEAR_MISS_SEVERITIES)}),
            ("--category", {"choices": list(NEAR_MISS_CATEGORIES)}),
        ),
    ),
    ("show", "show one near miss", (id_arg("near_miss_id"),)),
    (
        "review",
        "review a near miss, segregated from the reporter",
        (
            id_arg("near_miss_id"),
            text_arg("--review-notes", required=True),
            ("--reviewed-on", DATE_KWARGS),
            ("--close", {"action": "store_true"}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("welfare-summary", "open bands, overdue actions, unchecked crew", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("welfare", "check"): bind(run_welfare_check),
    ("welfare", "list"): bind(list_welfare_checks),
    ("welfare", "show"): bind(get_welfare_check),
    ("welfare", "complete"): bind(complete_welfare_check),
    ("welfare", "cancel"): bind(cancel_welfare_check),
    ("welfare", "action-add"): bind(add_welfare_action, required_dates=("due_on",)),
    ("welfare", "action-done"): bind(complete_welfare_action),
    ("welfare", "action-cancel"): bind(cancel_welfare_action),
    ("near-miss", "log"): bind(log_near_miss, required_dates=("occurred_on",)),
    ("near-miss", "list"): bind(list_near_misses),
    ("near-miss", "show"): bind(get_near_miss),
    ("near-miss", "review"): bind(review_near_miss),
    ("report", "welfare-summary"): bind(welfare_summary),
}

register, register_reports, dispatch = cli_module(
    groups=(
        ("welfare", "crew welfare checks", _COMMANDS),
        ("near-miss", "near-miss log", _NEAR_MISS),
    ),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
