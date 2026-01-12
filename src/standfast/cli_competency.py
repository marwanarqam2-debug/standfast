"""CLI commands for competency requirements, assessments and gaps."""

from __future__ import annotations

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
from standfast.competency import (
    list_assessments,
    list_requirements,
    record_assessment,
    remove_requirement,
    set_requirement,
)
from standfast.competency_reports import (
    apply_suggestions,
    booking_suggestions,
    expiry_forecast,
    gap_report,
)
from standfast.workforce import CREW_ROLES

_ROLE = ("--role", {"required": True, "choices": list(CREW_ROLES)})
_COURSE = text_arg("--course-code", required=True)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "requirement-set",
        "state the level a role needs for a course (1-3)",
        (_ROLE, _COURSE, int_arg("--required-level", required=True), text_arg("--notes")),
    ),
    (
        "requirements",
        "list competency requirements",
        (("--role", {"choices": list(CREW_ROLES)}), text_arg("--course-code")),
    ),
    ("requirement-remove", "remove a competency requirement", (id_arg("requirement_id"),)),
    (
        "assess",
        "record a competency assessment (append-only evidence)",
        (
            int_arg("--member-id", required=True),
            _COURSE,
            int_arg("--level", required=True),
            ("--assessed-on", {"required": True, "help": "ISO date"}),
            text_arg("--assessor", required=True),
            ("--expires-on", {"help": "ISO date; omit for no expiry"}),
            text_arg("--evidence"),
        ),
    ),
    (
        "assessments",
        "list competency assessments",
        (int_arg("--member-id"), text_arg("--course-code")),
    ),
    ("gaps", "member x requirement gap report", (as_of_arg(),)),
    (
        "expiry",
        "load-bearing assessments expiring soon",
        (as_of_arg(), int_arg("--within-days", default=180)),
    ),
    ("suggestions", "proposed draft sessions for unbooked gaps", (as_of_arg(),)),
    (
        "apply-suggestions",
        "create draft sessions for gap cohorts and book members",
        (
            ("--starts-on", {"required": True, "help": "ISO date for the draft sessions"}),
            ("--start-time", {"default": "09:00"}),
            ("--end-time", {"default": "17:00"}),
            as_of_arg(),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("competency-gaps", "competency gap report by member and course", (as_of_arg(),)),
    (
        "competency-expiry",
        "competency assessments expiring soon",
        (as_of_arg(), int_arg("--within-days", default=180)),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("competency", "requirement-set"): bind(set_requirement),
    ("competency", "requirements"): bind(list_requirements),
    ("competency", "requirement-remove"): bind(remove_requirement),
    ("competency", "assess"): bind(
        record_assessment, required_dates=("assessed_on",), dates=("expires_on",)
    ),
    ("competency", "assessments"): bind(list_assessments),
    ("competency", "gaps"): bind(gap_report, today_dates=("as_of",)),
    ("competency", "expiry"): bind(expiry_forecast, today_dates=("as_of",)),
    ("competency", "suggestions"): bind(booking_suggestions, today_dates=("as_of",)),
    ("competency", "apply-suggestions"): bind(
        apply_suggestions, required_dates=("starts_on",), today_dates=("as_of",)
    ),
    ("report", "competency-gaps"): bind(gap_report, today_dates=("as_of",)),
    ("report", "competency-expiry"): bind(expiry_forecast, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("competency", "competency requirements and assessments", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
