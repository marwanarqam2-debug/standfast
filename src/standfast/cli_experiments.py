"""CLI commands for pricing experiments."""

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
from standfast.experiment_lifecycle import (
    apply_experiment,
    cancel_experiment,
    conclude_experiment,
    preview_experiment_rate,
    record_outcome,
    start_experiment,
)
from standfast.experiment_reports import experiment_due, experiment_summary
from standfast.experiments import (
    EXPERIMENT_DECISIONS,
    EXPERIMENT_STATUSES,
    assign_all_customers,
    assign_customer,
    create_experiment,
    get_experiment,
    list_experiments,
    preview_assignment,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "draft a pricing experiment over two price lists",
        (
            text_arg("--name", required=True),
            text_arg("--hypothesis", required=True),
            int_arg("--control-price-list-id", required=True),
            int_arg("--variant-price-list-id", required=True),
            int_arg("--allocation-bp", required=True),
            ("--starts-on", {"required": True, **DATE_KWARGS}),
            ("--ends-on", {"required": True, **DATE_KWARGS}),
            ("--salt", {"help": "assignment hash salt (default: experiment name)"}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list pricing experiments",
        (("--status", {"choices": list(EXPERIMENT_STATUSES)}),),
    ),
    ("show", "show one pricing experiment with arm metrics", (id_arg("experiment_id"),)),
    (
        "preview-assignment",
        "show the arm a customer would land in (writes nothing)",
        (id_arg("experiment_id"), int_arg("--customer-id", required=True)),
    ),
    (
        "assign",
        "assign one customer to their hashed arm",
        (
            id_arg("experiment_id"),
            int_arg("--customer-id", required=True),
            ("--assigned-on", DATE_KWARGS),
        ),
    ),
    (
        "assign-all",
        "assign every non-closed customer not yet assigned",
        (id_arg("experiment_id"), ("--assigned-on", DATE_KWARGS)),
    ),
    (
        "start",
        "start observing an experiment",
        (id_arg("experiment_id"), ("--started-on", DATE_KWARGS)),
    ),
    (
        "preview-rate",
        "preview both arms' rates for a customer (preview only)",
        (
            id_arg("experiment_id"),
            int_arg("--customer-id", required=True),
            text_arg("--sku", required=True),
            ("--on-date", DATE_KWARGS),
            int_arg("--weeks", default=1),
        ),
    ),
    (
        "outcome",
        "record an outcome against the assigned arm",
        (
            id_arg("experiment_id"),
            int_arg("--customer-id", required=True),
            text_arg("--revenue", required=True, help_text="decimal revenue amount"),
            ("--recorded-on", DATE_KWARGS),
            int_arg("--hire-id"),
            ("--notes", {}),
        ),
    ),
    (
        "conclude",
        "conclude with a decision (segregated from creator)",
        (
            id_arg("experiment_id"),
            ("--decision", {"required": True, "choices": list(EXPERIMENT_DECISIONS)}),
            text_arg("--conclusion", required=True),
            ("--concluded-on", DATE_KWARGS),
        ),
    ),
    (
        "apply",
        "explicitly move variant customers onto the variant list",
        (id_arg("experiment_id"), ("--applied-on", DATE_KWARGS)),
    ),
    (
        "cancel",
        "cancel a draft or running experiment",
        (id_arg("experiment_id"), reason_arg(), ("--cancelled-on", DATE_KWARGS)),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("experiment-due", "running experiments past their window", (as_of_arg(),)),
    ("experiment-summary", "experiment counts, adoption and revenue", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("experiment", "add"): bind(create_experiment, required_dates=("starts_on", "ends_on")),
    ("experiment", "list"): bind(list_experiments),
    ("experiment", "show"): bind(get_experiment),
    ("experiment", "preview-assignment"): bind(preview_assignment),
    ("experiment", "assign"): bind(assign_customer, today_dates=("assigned_on",)),
    ("experiment", "assign-all"): bind(assign_all_customers, today_dates=("assigned_on",)),
    ("experiment", "start"): bind(start_experiment, today_dates=("started_on",)),
    ("experiment", "preview-rate"): bind(preview_experiment_rate, today_dates=("on_date",)),
    ("experiment", "outcome"): bind(
        record_outcome,
        today_dates=("recorded_on",),
        rename={"revenue_cents": "revenue"},
    ),
    ("experiment", "conclude"): bind(conclude_experiment, today_dates=("concluded_on",)),
    ("experiment", "apply"): bind(apply_experiment, today_dates=("applied_on",)),
    ("experiment", "cancel"): bind(cancel_experiment, today_dates=("cancelled_on",)),
    ("report", "experiment-due"): bind(experiment_due, today_dates=("as_of",)),
    ("report", "experiment-summary"): bind(experiment_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("experiment", "pricing experiments", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
