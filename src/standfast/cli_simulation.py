"""CLI commands for what-if simulation scenarios."""

from __future__ import annotations

from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    date_or_today,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.errors import ValidationError
from standfast.money import parse_money
from standfast.simulation import (
    SCENARIO_STATUSES,
    add_purchase,
    archive_scenario,
    compare_runs,
    create_scenario,
    get_run,
    get_scenario,
    list_runs,
    list_scenarios,
    remove_purchase,
    run_scenario,
)
from standfast.simulation_reports import clone_scenario, sensitivity

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "create a what-if scenario (price/demand change in basis points)",
        (
            text_arg("--name", required=True),
            int_arg("--price-change-bp", default=0),
            int_arg("--demand-change-bp", default=0),
            int_arg("--horizon-weeks", default=13),
            int_arg("--history-weeks", default=26),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list simulation scenarios",
        (("--status", {"choices": list(SCENARIO_STATUSES)}),),
    ),
    ("show", "show one scenario with purchases and runs", (id_arg("scenario_id"),)),
    ("archive", "archive a draft scenario", (id_arg("scenario_id"),)),
    (
        "purchase-add",
        "add or replace a fleet-purchase line on a draft scenario",
        (
            id_arg("scenario_id"),
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            text_arg("--unit-cost", required=True, help_text="unit cost, e.g. 250.00"),
        ),
    ),
    (
        "purchase-remove",
        "remove a fleet-purchase line from a draft scenario",
        (id_arg("scenario_id"), text_arg("--sku", required=True)),
    ),
    (
        "run",
        "run and store a projection (live data is never mutated)",
        (id_arg("scenario_id"), as_of_arg()),
    ),
    ("runs", "list stored simulation runs", (int_arg("--scenario-id"),)),
    ("run-show", "show one stored simulation run", (id_arg("run_id"),)),
    (
        "sensitivity",
        "project across price steps without storing runs",
        (
            id_arg("scenario_id"),
            text_arg("--steps", required=True, help_text="comma-separated basis points"),
            as_of_arg(),
        ),
    ),
    (
        "clone",
        "copy a scenario and its purchase lines under a new name",
        (id_arg("scenario_id"), text_arg("--name", required=True)),
    ),
    (
        "compare",
        "headline deltas between two stored runs",
        (id_arg("run_id"), id_arg("other_run_id")),
    ),
)


def _sensitivity(db: Any, args: Any, actor: Any) -> Any:
    del actor
    try:
        steps = [int(part) for part in str(args.steps).split(",") if part.strip()]
    except ValueError:
        raise ValidationError(
            "steps must be comma-separated integers", code="simulation_steps_invalid"
        ) from None
    return sensitivity(
        db,
        scenario_id=args.scenario_id,
        as_of=date_or_today(args.as_of, "as-of date"),
        price_steps_bp=steps,
    )


def _purchase_add(db: Any, args: Any, actor: Any) -> Any:
    return add_purchase(
        db,
        actor=actor(args),
        scenario_id=args.scenario_id,
        sku=args.sku,
        quantity=args.quantity,
        unit_cost_cents=parse_money(args.unit_cost, field="unit cost"),
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("scenario", "add"): bind(create_scenario),
    ("scenario", "list"): bind(list_scenarios),
    ("scenario", "show"): bind(get_scenario),
    ("scenario", "archive"): bind(archive_scenario),
    ("scenario", "purchase-add"): _purchase_add,
    ("scenario", "purchase-remove"): bind(remove_purchase),
    ("scenario", "run"): bind(run_scenario, today_dates=("as_of",)),
    ("scenario", "runs"): bind(list_runs),
    ("scenario", "run-show"): bind(get_run),
    ("scenario", "compare"): bind(compare_runs),
    ("scenario", "sensitivity"): _sensitivity,
    ("scenario", "clone"): bind(clone_scenario),
}

register, register_reports, dispatch = cli_module(
    groups=(("scenario", "what-if simulation scenarios", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
