"""CLI commands for yard slotting plans."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
)
from standfast.slotting import (
    SLOTTING_STATUSES,
    apply_slotting_plan,
    archive_slotting_plan,
    create_slotting_plan,
    get_slotting_plan,
    list_slotting_plans,
    pick_frequency,
    slotting_summary,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "plan",
        "suggest transfers covering exact pick shortfalls at a yard",
        (
            int_arg("--yard-id", required=True),
            as_of_arg(),
            int_arg("--window-days", default=90),
            ("--notes", {}),
        ),
    ),
    (
        "frequency",
        "exact pick events and quantity per component at a yard",
        (int_arg("--yard-id", required=True), as_of_arg(), int_arg("--window-days", default=90)),
    ),
    (
        "list",
        "list slotting plans",
        (("--status", {"choices": list(SLOTTING_STATUSES)}), int_arg("--yard-id")),
    ),
    ("show", "show one plan with its lines", (id_arg("plan_id"),)),
    (
        "apply",
        "apply a draft as draft transfers, segregated from its creator",
        (id_arg("plan_id"), ("--applied-on", _DATE)),
    ),
    ("archive", "archive a draft plan", (id_arg("plan_id"),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("slotting-summary", "plans by status and draft suggestion volume", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("slotting", "plan"): bind(create_slotting_plan),
    ("slotting", "frequency"): bind(pick_frequency),
    ("slotting", "list"): bind(list_slotting_plans),
    ("slotting", "show"): bind(get_slotting_plan),
    ("slotting", "apply"): bind(apply_slotting_plan),
    ("slotting", "archive"): bind(archive_slotting_plan),
    ("report", "slotting-summary"): bind(slotting_summary),
}

register, register_reports, dispatch = cli_module(
    groups=(("slotting", "yard slotting plans", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
