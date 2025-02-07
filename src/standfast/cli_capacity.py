"""CLI commands for yard capacity plans."""

from __future__ import annotations

from standfast.capacity import (
    PLAN_STATUSES,
    apply_rebalance,
    archive_plan,
    compare_plans,
    create_plan,
    get_plan,
    list_plans,
    overflow_report,
    rebalance_suggestions,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "snapshot locations and project stock by a growth assumption",
        (
            text_arg("--name", required=True),
            as_of_arg(),
            int_arg("--horizon-weeks", default=12),
            int_arg("--growth-bp", default=0),
            text_arg("--notes"),
        ),
    ),
    ("list", "list capacity plans", (("--status", {"choices": list(PLAN_STATUSES)}),)),
    ("show", "show one plan with its lines", (id_arg("plan_id"),)),
    ("overflow", "projected overflow by yard", (id_arg("plan_id"),)),
    ("suggestions", "rebalancing moves relieving overflow", (id_arg("plan_id"),)),
    (
        "apply",
        "create draft transfers from suggestions (exactly once)",
        (id_arg("plan_id"),),
    ),
    ("archive", "archive a draft plan", (id_arg("plan_id"),)),
    (
        "compare",
        "line-by-line difference between two plans",
        (id_arg("plan_id"), id_arg("other_plan_id")),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("capacity", "add"): bind(create_plan, today_dates=("as_of",)),
    ("capacity", "list"): bind(list_plans),
    ("capacity", "show"): bind(get_plan),
    ("capacity", "overflow"): bind(overflow_report),
    ("capacity", "suggestions"): bind(rebalance_suggestions),
    ("capacity", "apply"): bind(apply_rebalance),
    ("capacity", "archive"): bind(archive_plan),
    ("capacity", "compare"): bind(compare_plans),
}

register, register_reports, dispatch = cli_module(
    groups=(("capacity", "yard capacity planning", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
