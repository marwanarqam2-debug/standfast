"""CLI commands for dismantle plans."""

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
from standfast.dismantle import (
    PLAN_STATUSES,
    STEP_KINDS,
    add_step,
    create_plan,
    get_plan,
    list_plans,
    reverse_erection_steps,
    set_forecast,
)
from standfast.dismantle_lifecycle import (
    activate_plan,
    cancel_plan,
    complete_plan,
    complete_step,
    record_recovery,
    skip_step,
    start_step,
)
from standfast.dismantle_reports import dismantle_recovery, dismantle_summary

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "draft a dismantle plan for a live hire",
        (
            text_arg("--name", required=True),
            int_arg("--hire-id", required=True),
            ("--planned-start", {"required": True, **DATE_KWARGS}),
            ("--planned-end", {"required": True, **DATE_KWARGS}),
            int_arg("--erection-plan-id"),
            int_arg("--site-id"),
            int_arg("--crew-id"),
            int_arg("--vehicle-id"),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list dismantle plans",
        (
            ("--status", {"choices": list(PLAN_STATUSES)}),
            int_arg("--hire-id"),
            as_of_arg(),
        ),
    ),
    ("show", "show one dismantle plan with recovery", (id_arg("plan_id"), as_of_arg())),
    (
        "step-add",
        "add a strike step to a draft plan",
        (
            id_arg("plan_id"),
            text_arg("--title", required=True),
            ("--kind", {"choices": list(STEP_KINDS), "default": "other"}),
            ("--planned-start", {"required": True, **DATE_KWARGS}),
            ("--planned-end", {"required": True, **DATE_KWARGS}),
            int_arg("--weight-bp", required=True),
            int_arg("--sequence"),
        ),
    ),
    (
        "reverse-erection",
        "seed strike steps by reversing the linked erection plan",
        (id_arg("plan_id"),),
    ),
    (
        "forecast",
        "adjust one recovery forecast",
        (
            id_arg("plan_id"),
            text_arg("--sku", required=True),
            int_arg("--forecast-quantity", required=True),
        ),
    ),
    (
        "activate",
        "activate a draft plan (weights must sum to 10000bp)",
        (id_arg("plan_id"), as_of_arg()),
    ),
    ("step-start", "start a strike step in sequence", (id_arg("step_id"), as_of_arg())),
    (
        "step-complete",
        "complete a strike step",
        (id_arg("step_id"), as_of_arg(), ("--delay-reason", {})),
    ),
    (
        "step-skip",
        "skip a strike step with a reason",
        (id_arg("step_id"), reason_arg(), as_of_arg()),
    ),
    (
        "recovery",
        "record recovered/damaged/lost for one component",
        (
            id_arg("plan_id"),
            text_arg("--sku", required=True),
            int_arg("--recovered-quantity", required=True),
            int_arg("--damaged-quantity", default=0),
            int_arg("--lost-quantity", default=0),
            ("--recorded-on", DATE_KWARGS),
            ("--notes", {}),
        ),
    ),
    (
        "complete",
        "complete a plan (steps resolved, recovery recorded)",
        (id_arg("plan_id"), as_of_arg()),
    ),
    ("cancel", "cancel a draft or active plan", (id_arg("plan_id"), reason_arg(), as_of_arg())),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("dismantle-recovery", "recovery variance per plan, worst shortfall first", (as_of_arg(),)),
    ("dismantle-summary", "dismantle counts and exact unit totals", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("dismantle", "add"): bind(create_plan, required_dates=("planned_start", "planned_end")),
    ("dismantle", "list"): bind(list_plans, today_dates=("as_of",)),
    ("dismantle", "show"): bind(get_plan, today_dates=("as_of",)),
    ("dismantle", "step-add"): bind(add_step, required_dates=("planned_start", "planned_end")),
    ("dismantle", "reverse-erection"): bind(reverse_erection_steps),
    ("dismantle", "forecast"): bind(set_forecast),
    ("dismantle", "activate"): bind(activate_plan, today_dates=("as_of",)),
    ("dismantle", "step-start"): bind(start_step, today_dates=("as_of",)),
    ("dismantle", "step-complete"): bind(complete_step, today_dates=("as_of",)),
    ("dismantle", "step-skip"): bind(skip_step, today_dates=("as_of",)),
    ("dismantle", "recovery"): bind(record_recovery, today_dates=("recorded_on",)),
    ("dismantle", "complete"): bind(complete_plan, today_dates=("as_of",)),
    ("dismantle", "cancel"): bind(cancel_plan, today_dates=("as_of",)),
    ("report", "dismantle-recovery"): bind(dismantle_recovery, today_dates=("as_of",)),
    ("report", "dismantle-summary"): bind(dismantle_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("dismantle", "dismantle plans and component recovery", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
