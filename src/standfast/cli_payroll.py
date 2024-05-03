"""CLI commands for payroll pay runs and deduction rules."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.deductions import (
    DEDUCTION_KINDS,
    DEDUCTION_STATUSES,
    add_deduction_rule,
    archive_deduction_rule,
    list_deduction_rules,
)
from standfast.payroll import (
    PAY_RUN_STATUSES,
    PAYMENT_METHODS,
    create_pay_run,
    get_pay_run,
    list_pay_runs,
)
from standfast.payroll_lifecycle import approve_pay_run, cancel_pay_run, pay_pay_run
from standfast.payroll_reports import (
    deduction_totals,
    pay_run_summary,
    unpaid_approved_report,
    ytd_report,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "deductions-list",
        "list configured deduction rules",
        (("--status", {"choices": list(DEDUCTION_STATUSES)}),),
    ),
    (
        "deductions-add",
        "add a configured deduction rule (bp of gross or flat cents)",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            ("--kind", {"required": True, "choices": list(DEDUCTION_KINDS)}),
            int_arg("--rate-bp"),
            int_arg("--flat-cents"),
            int_arg("--cap-cents"),
        ),
    ),
    ("deductions-archive", "archive a deduction rule", (id_arg("rule_id"),)),
    (
        "create",
        "create a draft pay run from approved timesheets in the period",
        (
            ("--period-start", {"required": True, **_DATE}),
            ("--period-end", {"required": True, **_DATE}),
            ("--pay-date", {"required": True, **_DATE}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list pay runs",
        (("--status", {"choices": list(PAY_RUN_STATUSES)}),),
    ),
    ("show", "show one pay run with lines and deductions", (id_arg("pay_run_id"),)),
    ("approve", "approve a draft pay run (not the creator)", (id_arg("pay_run_id"),)),
    (
        "pay",
        "pay an approved pay run, marking its timesheets paid",
        (
            id_arg("pay_run_id"),
            ("--method", {"choices": list(PAYMENT_METHODS), "default": "bank_transfer"}),
            ("--reference", {}),
        ),
    ),
    (
        "cancel",
        "cancel an unpaid pay run, freeing its timesheets",
        (id_arg("pay_run_id"), reason_arg()),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("payroll-ytd", "paid year-to-date per member", (int_arg("--year", required=True),)),
    (
        "payroll-deductions",
        "paid deduction totals by configured code",
        (("--date-from", _DATE), ("--date-to", _DATE)),
    ),
    ("payroll-unpaid", "approved timesheets not in any pay run", (as_of_arg(),)),
    ("payroll-summary", "pay runs by status with totals", ()),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "payroll", "payroll pay runs and configured deductions", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("payroll", "deductions-list"): bind(list_deduction_rules),
    ("payroll", "deductions-add"): bind(add_deduction_rule),
    ("payroll", "deductions-archive"): bind(archive_deduction_rule),
    ("payroll", "create"): bind(
        create_pay_run, required_dates=("period_start", "period_end", "pay_date")
    ),
    ("payroll", "list"): bind(list_pay_runs),
    ("payroll", "show"): bind(get_pay_run),
    ("payroll", "approve"): bind(approve_pay_run),
    ("payroll", "pay"): bind(pay_pay_run),
    ("payroll", "cancel"): bind(cancel_pay_run),
    ("report", "payroll-ytd"): bind(ytd_report),
    ("report", "payroll-deductions"): bind(deduction_totals, dates=("date_from", "date_to")),
    ("report", "payroll-unpaid"): bind(unpaid_approved_report, dates=("as_of",)),
    ("report", "payroll-summary"): bind(pay_run_summary),
}

dispatch = make_dispatch(_HANDLERS)
