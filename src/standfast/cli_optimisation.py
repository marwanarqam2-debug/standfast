"""CLI commands for stock optimisation runs."""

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
from standfast.optimisation import (
    RUN_STATUSES,
    apply_run,
    archive_run,
    get_run,
    list_runs,
    run_optimisation,
)
from standfast.optimisation_reports import capital_by_supplier, exposed_lines, run_summary

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "run",
        "compute a safety-stock optimisation run for the whole fleet",
        (
            as_of_arg(),
            int_arg("--service-level-bp", default=9500),
            int_arg("--review-days", default=7),
            int_arg("--history-weeks", default=26),
            int_arg("--default-lead-days", default=14),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list optimisation runs",
        (("--status", {"choices": list(RUN_STATUSES)}),),
    ),
    ("show", "show one run with every component line", (id_arg("run_id"),)),
    ("summary", "headline numbers for one run", (id_arg("run_id"),)),
    ("capital", "reorder capital grouped by supplier", (id_arg("run_id"),)),
    ("exposed", "lines below safety stock alone", (id_arg("run_id"),)),
    (
        "apply",
        "create draft purchase orders from a run (never sends them)",
        (id_arg("run_id"),),
    ),
    ("archive", "archive a draft run", (id_arg("run_id"),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("optimise", "run"): bind(run_optimisation, today_dates=("as_of",)),
    ("optimise", "list"): bind(list_runs),
    ("optimise", "show"): bind(get_run),
    ("optimise", "summary"): bind(run_summary),
    ("optimise", "capital"): bind(capital_by_supplier),
    ("optimise", "exposed"): bind(exposed_lines),
    ("optimise", "apply"): bind(apply_run),
    ("optimise", "archive"): bind(archive_run),
}

register, register_reports, dispatch = cli_module(
    groups=(("optimise", "stock optimisation and safety stock", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
