"""CLI commands for erection planning."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.erection import (
    PLAN_STATUSES,
    STEP_KINDS,
    add_step,
    create_plan,
    get_plan,
    list_plans,
)
from standfast.erection_lifecycle import (
    activate_plan,
    cancel_plan,
    complete_plan,
    complete_step,
    skip_step,
    start_step,
)
from standfast.erection_reports import delay_report, hold_points_report, progress_report

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "plan-add",
        "create a draft erection plan",
        (
            text_arg("--name", required=True),
            ("--planned-start", {"required": True, **_DATE}),
            ("--planned-end", {"required": True, **_DATE}),
            int_arg("--design-id"),
            int_arg("--hire-id"),
            int_arg("--site-id"),
            int_arg("--crew-id"),
            ("--notes", {}),
            as_of_arg(),
        ),
    ),
    (
        "plan-list",
        "list erection plans with progress",
        (
            ("--status", {"choices": list(PLAN_STATUSES)}),
            int_arg("--hire-id"),
            as_of_arg(),
        ),
    ),
    ("plan-show", "show one erection plan with steps", (id_arg("plan_id"), as_of_arg())),
    (
        "step-add",
        "add a weighted step to a plan",
        (
            id_arg("plan_id"),
            text_arg("--title", required=True),
            ("--planned-start", {"required": True, **_DATE}),
            ("--planned-end", {"required": True, **_DATE}),
            int_arg("--weight-bp", required=True),
            ("--kind", {"choices": list(STEP_KINDS), "default": "other"}),
            int_arg("--sequence"),
            ("--hold-point", {"action": "store_true"}),
            int_arg("--crew-id"),
            int_arg("--kit-id"),
            ("--notes", {}),
            as_of_arg(),
        ),
    ),
    (
        "plan-activate",
        "activate a plan (weights must sum to 10000bp)",
        (id_arg("plan_id"), as_of_arg()),
    ),
    (
        "step-start",
        "start a step (earlier steps must be resolved)",
        (id_arg("step_id"), as_of_arg()),
    ),
    (
        "step-complete",
        "complete a step (hold points need inspection sign-off)",
        (
            id_arg("step_id"),
            as_of_arg(),
            int_arg("--inspection-id"),
            ("--signoff-by", {}),
            ("--delay-reason", {}),
        ),
    ),
    (
        "step-skip",
        "skip a non-hold-point step with a reason",
        (id_arg("step_id"), reason_arg(), as_of_arg()),
    ),
    ("plan-complete", "complete a plan (all steps resolved)", (id_arg("plan_id"), as_of_arg())),
    (
        "plan-cancel",
        "cancel a draft/active plan with a reason",
        (id_arg("plan_id"), reason_arg(), as_of_arg()),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("erection-progress", "erection plan progress in basis points", (as_of_arg(),)),
    ("erection-delays", "late and overdue erection steps", (as_of_arg(),)),
    ("erection-hold-points", "outstanding erection hold points", (as_of_arg(),)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "erection", "erection plans and sequenced steps", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("erection", "plan-add"): bind(
        create_plan, required_dates=("planned_start", "planned_end"), dates=("as_of",)
    ),
    ("erection", "plan-list"): bind(list_plans, dates=("as_of",)),
    ("erection", "plan-show"): bind(get_plan, dates=("as_of",)),
    ("erection", "step-add"): bind(
        add_step, required_dates=("planned_start", "planned_end"), dates=("as_of",)
    ),
    ("erection", "plan-activate"): bind(activate_plan, dates=("as_of",)),
    ("erection", "step-start"): bind(start_step, dates=("as_of",)),
    ("erection", "step-complete"): bind(complete_step, dates=("as_of",)),
    ("erection", "step-skip"): bind(skip_step, dates=("as_of",)),
    ("erection", "plan-complete"): bind(complete_plan, dates=("as_of",)),
    ("erection", "plan-cancel"): bind(cancel_plan, dates=("as_of",)),
    ("report", "erection-progress"): bind(progress_report, dates=("as_of",)),
    ("report", "erection-delays"): bind(delay_report, dates=("as_of",)),
    ("report", "erection-hold-points"): bind(hold_points_report, dates=("as_of",)),
}

dispatch = make_dispatch(_HANDLERS)
