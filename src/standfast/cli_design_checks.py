"""CLI commands for independent design checks."""

from __future__ import annotations

from standfast.cli_args import (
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
from standfast.design_checks import (
    DESIGN_CHECK_STATUSES,
    FINDING_CATEGORIES,
    FINDING_SEVERITIES,
    add_design_finding,
    cancel_design_check,
    decide_design_check,
    design_check_summary,
    get_design_check,
    list_design_checks,
    open_design_check,
    resolve_design_finding,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "open",
        "open an independent check; checker must not be the designer",
        (
            int_arg("--design-id", required=True),
            text_arg("--checker", required=True),
            ("--requested-on", _DATE),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list design checks",
        (
            ("--status", {"choices": list(DESIGN_CHECK_STATUSES)}),
            int_arg("--design-id"),
            ("--checker", {}),
        ),
    ),
    ("show", "show one check with its findings", (id_arg("check_id"),)),
    (
        "finding-add",
        "raise a finding (named checker only)",
        (
            int_arg("--check-id", required=True),
            ("--severity", {"required": True, "choices": list(FINDING_SEVERITIES)}),
            ("--category", {"required": True, "choices": list(FINDING_CATEGORIES)}),
            text_arg("--description", required=True),
        ),
    ),
    (
        "finding-resolve",
        "resolve a finding, or accept a non-critical one",
        (
            id_arg("finding_id"),
            text_arg("--resolution", required=True),
            ("--accept", {"action": "store_true"}),
            ("--resolved-on", _DATE),
        ),
    ),
    (
        "decide",
        "sign off or reject; verdict derived from open findings",
        (
            id_arg("check_id"),
            text_arg("--summary", required=True),
            ("--fail", {"action": "store_true"}),
            ("--decided-on", _DATE),
        ),
    ),
    ("cancel", "cancel an open check with a reason", (id_arg("check_id"), reason_arg())),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "design-check-summary",
        "open critical findings, stale checks, unchecked finals",
        (as_of_arg(),),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("design-check", "open"): bind(open_design_check),
    ("design-check", "list"): bind(list_design_checks),
    ("design-check", "show"): bind(get_design_check),
    ("design-check", "finding-add"): bind(add_design_finding),
    ("design-check", "finding-resolve"): bind(resolve_design_finding),
    ("design-check", "decide"): bind(decide_design_check),
    ("design-check", "cancel"): bind(cancel_design_check),
    ("report", "design-check-summary"): bind(design_check_summary),
}

register, register_reports, dispatch = cli_module(
    groups=(("design-check", "independent design checks", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
