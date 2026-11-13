"""CLI commands for multi-site programmes."""

from __future__ import annotations

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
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
from standfast.programme_phases import (
    add_phase,
    cancel_phase,
    complete_phase,
    link_phase_hire,
    link_phase_job,
    reschedule_phase,
    start_phase,
)
from standfast.programme_schedule import (
    add_dependency,
    critical_path,
    programme_timeline,
    remove_dependency,
    slippage_report,
)
from standfast.programmes import (
    PROGRAMME_STATUSES,
    activate_programme,
    cancel_programme,
    complete_programme,
    create_programme,
    get_programme,
    list_programmes,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft programme for a customer",
        (
            int_arg("--customer-id", required=True),
            text_arg("--title", required=True),
            ("--starts-on", REQUIRED_DATE_KWARGS),
            ("--target-end-on", REQUIRED_DATE_KWARGS),
            text_arg("--notes"),
        ),
    ),
    (
        "list",
        "list programmes",
        (("--status", {"choices": list(PROGRAMME_STATUSES)}), int_arg("--customer-id")),
    ),
    ("show", "show one programme with phases and dependencies", (id_arg("programme_id"),)),
    ("activate", "activate a draft programme with live phases", (id_arg("programme_id"),)),
    (
        "complete",
        "complete a programme whose phases are settled",
        (id_arg("programme_id"), ("--completed-on", REQUIRED_DATE_KWARGS)),
    ),
    ("cancel", "cancel a programme with a reason", (id_arg("programme_id"), reason_arg())),
    (
        "phase-add",
        "add a planned phase (end derives from duration)",
        (
            id_arg("programme_id"),
            text_arg("--name", required=True),
            ("--planned-start-on", REQUIRED_DATE_KWARGS),
            int_arg("--duration-days", required=True),
            int_arg("--site-id"),
            text_arg("--notes"),
        ),
    ),
    (
        "phase-reschedule",
        "move a still-planned phase",
        (
            id_arg("phase_id"),
            ("--planned-start-on", REQUIRED_DATE_KWARGS),
            int_arg("--duration-days"),
        ),
    ),
    (
        "phase-start",
        "start a planned phase",
        (id_arg("phase_id"), ("--actual-start-on", REQUIRED_DATE_KWARGS)),
    ),
    (
        "phase-complete",
        "complete an in-progress phase",
        (id_arg("phase_id"), ("--actual-end-on", REQUIRED_DATE_KWARGS)),
    ),
    ("phase-cancel", "cancel a phase with a reason", (id_arg("phase_id"), reason_arg())),
    (
        "phase-link-hire",
        "link the executing hire to a phase",
        (id_arg("phase_id"), int_arg("--hire-id", required=True)),
    ),
    (
        "phase-link-job",
        "link the executing job to a phase",
        (id_arg("phase_id"), int_arg("--job-id", required=True)),
    ),
    (
        "depend",
        "phase depends on another finishing first (cycles refused)",
        (
            id_arg("phase_id"),
            int_arg("--depends-on-phase-id", required=True),
            int_arg("--lag-days", default=0),
        ),
    ),
    (
        "undepend",
        "remove a phase dependency",
        (id_arg("phase_id"), int_arg("--depends-on-phase-id", required=True)),
    ),
    (
        "critical-path",
        "earliest/latest dates, float and critical phases",
        (id_arg("programme_id"),),
    ),
    ("slippage", "forecast finish vs target for live programmes", (as_of_arg(),)),
    ("timeline", "live phases grouped by site", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("programme", "create"): bind(create_programme, required_dates=("starts_on", "target_end_on")),
    ("programme", "list"): bind(list_programmes),
    ("programme", "show"): bind(get_programme),
    ("programme", "activate"): bind(activate_programme),
    ("programme", "complete"): bind(complete_programme, required_dates=("completed_on",)),
    ("programme", "cancel"): bind(cancel_programme),
    ("programme", "phase-add"): bind(add_phase, required_dates=("planned_start_on",)),
    ("programme", "phase-reschedule"): bind(reschedule_phase, required_dates=("planned_start_on",)),
    ("programme", "phase-start"): bind(start_phase, required_dates=("actual_start_on",)),
    ("programme", "phase-complete"): bind(complete_phase, required_dates=("actual_end_on",)),
    ("programme", "phase-cancel"): bind(cancel_phase),
    ("programme", "phase-link-hire"): bind(link_phase_hire),
    ("programme", "phase-link-job"): bind(link_phase_job),
    ("programme", "depend"): bind(add_dependency),
    ("programme", "undepend"): bind(remove_dependency),
    ("programme", "critical-path"): bind(critical_path),
    ("programme", "slippage"): bind(slippage_report, today_dates=("as_of",)),
    ("programme", "timeline"): bind(programme_timeline, today_dates=("as_of",)),
    ("report", "programme-timeline"): bind(programme_timeline, today_dates=("as_of",)),
    ("report", "programme-slippage"): bind(slippage_report, today_dates=("as_of",)),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("programme-slippage", "programme forecast finish vs target", (as_of_arg(),)),
    ("programme-timeline", "live programme phases by site", (as_of_arg(),)),
)

register, register_reports, dispatch = cli_module(
    groups=(("programme", "multi-site programmes and phases", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
