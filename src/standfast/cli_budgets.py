"""CLI commands for budgets, variance/forecast reports and job costing."""

from __future__ import annotations

import argparse

from standfast.budget_reports import allocation_report, forecast_report, variance_report
from standfast.budgets import (
    COST_CATEGORIES,
    REVENUE_CATEGORIES,
    activate_budget,
    close_budget,
    create_budget,
    get_budget,
    list_budgets,
    set_allocation,
    set_budget_line,
    spread_annual_line,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    text_arg,
)
from standfast.job_costing import hire_costing, job_costing, margin_report, set_cost_estimate
from standfast.money import parse_money

_CATEGORIES = [*REVENUE_CATEGORIES, *COST_CATEGORIES]


_BUDGET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft budget",
        (
            text_arg("--name", required=True),
            ("--start-month", {"required": True, "help": "YYYY-MM"}),
            int_arg("--months", default=12),
            ("--notes", {}),
        ),
    ),
    ("show", "show a budget with lines and allocations", (id_arg("budget_id"),)),
    (
        "list",
        "list budgets with totals",
        (("--status", {"choices": ["draft", "active", "closed"]}),),
    ),
    (
        "line",
        "set one category/month amount (draft only)",
        (
            id_arg("budget_id"),
            ("--category", {"required": True, "choices": _CATEGORIES}),
            ("--month", {"required": True, "help": "YYYY-MM"}),
            ("--amount", {"required": True, "help": "decimal amount"}),
            ("--notes", {}),
        ),
    ),
    (
        "spread",
        "spread a total evenly across the months",
        (
            id_arg("budget_id"),
            ("--category", {"required": True, "choices": _CATEGORIES}),
            ("--total", {"required": True, "help": "decimal amount"}),
        ),
    ),
    (
        "allocate",
        "set a yard cost-centre share in bp",
        (
            id_arg("budget_id"),
            int_arg("--yard-id", required=True),
            ("--bp", {"type": int, "required": True, "help": "0 removes the share"}),
        ),
    ),
    (
        "activate",
        "activate a draft budget (needs at least one line)",
        (id_arg("budget_id"),),
    ),
    ("close", "close an active budget", (id_arg("budget_id"),)),
)

_COSTING_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "estimate",
        "set the cost estimate for a hire or job",
        (
            int_arg("--hire-id"),
            int_arg("--job-id"),
            ("--labour", {"default": "0", "help": "decimal amount"}),
            ("--transport", {"default": "0", "help": "decimal amount"}),
            ("--materials", {"default": "0", "help": "decimal amount"}),
            ("--other", {"default": "0", "help": "decimal amount"}),
            ("--notes", {}),
        ),
    ),
    ("hire", "estimated vs actual cost and margin for a hire", (id_arg("hire_id"),)),
    ("job", "estimated vs actual cost for a job", (id_arg("job_id"),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("budget-variance", "actuals vs budget by category/month", (id_arg("budget_id"),)),
    (
        "budget-forecast",
        "rolling forecast: actuals plus budget",
        (id_arg("budget_id"), ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})),
    ),
    (
        "budget-allocations",
        "budget totals split across yard cost centres",
        (id_arg("budget_id"),),
    ),
    ("costing-margin", "hire margins, worst first", (int_arg("--limit", default=50),)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "budget", "budgets and cost-centre allocations", _BUDGET_COMMANDS)
    add_group(sub, "costing", "job costing and margins", _COSTING_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("budget", "create"): bind(create_budget),
    ("budget", "show"): bind(get_budget),
    ("budget", "list"): bind(list_budgets),
    ("budget", "line"): lambda db, args, actor: set_budget_line(
        db,
        actor=actor(args),
        budget_id=args.budget_id,
        category=args.category,
        month=args.month,
        amount_cents=parse_money(args.amount, field="budget amount"),
        notes=args.notes,
    ),
    ("budget", "spread"): lambda db, args, actor: spread_annual_line(
        db,
        actor=actor(args),
        budget_id=args.budget_id,
        category=args.category,
        total_cents=parse_money(args.total, field="budget total"),
    ),
    ("budget", "allocate"): bind(set_allocation, rename={"allocation_bp": "bp"}),
    ("budget", "activate"): bind(activate_budget),
    ("budget", "close"): bind(close_budget),
    ("costing", "estimate"): lambda db, args, actor: set_cost_estimate(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        job_id=args.job_id,
        labour_cents=parse_money(args.labour, field="labour estimate"),
        transport_cents=parse_money(args.transport, field="transport estimate"),
        materials_cents=parse_money(args.materials, field="materials estimate"),
        other_cents=parse_money(args.other, field="other estimate"),
        notes=args.notes,
    ),
    ("costing", "hire"): bind(hire_costing),
    ("costing", "job"): bind(job_costing),
    ("report", "budget-variance"): bind(variance_report),
    ("report", "budget-forecast"): bind(forecast_report, today_dates=("as_of",)),
    ("report", "budget-allocations"): bind(allocation_report),
    ("report", "costing-margin"): bind(margin_report),
}

dispatch = make_dispatch(_HANDLERS)
