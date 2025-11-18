"""CLI commands for data-quality rules and runs."""

from __future__ import annotations

from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.data_quality import (
    SEVERITIES,
    create_rule,
    get_run,
    install_standard_rules,
    list_rules,
    list_runs,
    run_rules,
    set_rule_enabled,
)
from standfast.data_quality_checks import CHECK_KINDS
from standfast.data_quality_reports import (
    data_quality_summary,
    data_quality_trend,
    persistent_violations,
)
from standfast.validate import parse_date

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "rule-create",
        "create a data-quality rule from the closed check catalogue",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            ("--check-kind", {"required": True, "choices": list(CHECK_KINDS)}),
            ("--severity", {"choices": list(SEVERITIES), "default": "warning"}),
            int_arg("--threshold-days"),
            text_arg("--description"),
        ),
    ),
    ("install-standard", "install the standard rule catalogue (idempotent)", ()),
    (
        "rules",
        "list data-quality rules",
        (
            ("--enabled", {"action": "store_true", "default": None}),
            ("--check-kind", {"choices": list(CHECK_KINDS)}),
        ),
    ),
    ("rule-enable", "enable a rule", (id_arg("rule_id"),)),
    ("rule-disable", "disable a rule (history kept)", (id_arg("rule_id"),)),
    (
        "run",
        "run enabled rules and store violations (exit 1 on error/critical)",
        (("--run-on", {"required": True, "help": "ISO date"}),),
    ),
    ("runs", "list stored runs, newest first", (int_arg("--limit", default=20),)),
    ("show-run", "show one run with its violations", (id_arg("run_id"),)),
    ("summary", "rule counts and the latest run", ()),
    ("trend", "violation counts across stored runs", (int_arg("--limit", default=12),)),
    (
        "persistent",
        "entities flagged in every recent run",
        (int_arg("--runs", default=3),),
    ),
)


def _run(db: Any, args: Any, actor: Any) -> Any:
    result = run_rules(db, actor=actor(args), run_on=parse_date(args.run_on, field="run on"))
    result["exit_code"] = 1 if int(result["critical_count"]) + int(result["error_count"]) else 0
    return result


def _rules(db: Any, args: Any, actor: Any) -> Any:
    return list_rules(
        db,
        enabled=True if args.enabled else None,
        check_kind=args.check_kind,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("data-quality", "rule-create"): bind(create_rule),
    ("data-quality", "install-standard"): bind(install_standard_rules),
    ("data-quality", "rules"): _rules,
    ("data-quality", "rule-enable"): bind(set_rule_enabled, consts={"enabled": True}),
    ("data-quality", "rule-disable"): bind(set_rule_enabled, consts={"enabled": False}),
    ("data-quality", "run"): _run,
    ("data-quality", "runs"): bind(list_runs),
    ("data-quality", "show-run"): bind(get_run),
    ("data-quality", "summary"): bind(data_quality_summary),
    ("data-quality", "trend"): bind(data_quality_trend),
    ("data-quality", "persistent"): bind(persistent_violations),
    ("report", "data-quality"): bind(data_quality_summary),
    ("report", "data-quality-trend"): bind(data_quality_trend),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("data-quality", "data-quality rules and latest run", ()),
    (
        "data-quality-trend",
        "violation counts across stored runs",
        (int_arg("--limit", default=12),),
    ),
)

register, register_reports, dispatch = cli_module(
    groups=(("data-quality", "data-quality rules and runs", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
