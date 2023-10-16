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
    date_or_today,
    make_dispatch,
)
from standfast.job_costing import hire_costing, job_costing, margin_report, set_cost_estimate
from standfast.money import parse_money

_CATEGORIES = [*REVENUE_CATEGORIES, *COST_CATEGORIES]


_BUDGET_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft budget",
        (
            ("--name", {"required": True}),
            ("--start-month", {"required": True, "help": "YYYY-MM"}),
            ("--months", {"type": int, "default": 12}),
            ("--notes", {}),
        ),
    ),
    ("show", "show a budget with lines and allocations", (("budget_id", {"type": int}),)),
    (
        "list",
        "list budgets with totals",
        (("--status", {"choices": ["draft", "active", "closed"]}),),
    ),
    (
        "line",
        "set one category/month amount (draft only)",
        (
            ("budget_id", {"type": int}),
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
            ("budget_id", {"type": int}),
            ("--category", {"required": True, "choices": _CATEGORIES}),
            ("--total", {"required": True, "help": "decimal amount"}),
        ),
    ),
    (
        "allocate",
        "set a yard cost-centre share in bp",
        (
            ("budget_id", {"type": int}),
            ("--yard-id", {"type": int, "required": True}),
            ("--bp", {"type": int, "required": True, "help": "0 removes the share"}),
        ),
    ),
    (
        "activate",
        "activate a draft budget (needs at least one line)",
        (("budget_id", {"type": int}),),
    ),
    ("close", "close an active budget", (("budget_id", {"type": int}),)),
)

_COSTING_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "estimate",
        "set the cost estimate for a hire or job",
        (
            ("--hire-id", {"type": int}),
            ("--job-id", {"type": int}),
            ("--labour", {"default": "0", "help": "decimal amount"}),
            ("--transport", {"default": "0", "help": "decimal amount"}),
            ("--materials", {"default": "0", "help": "decimal amount"}),
            ("--other", {"default": "0", "help": "decimal amount"}),
            ("--notes", {}),
        ),
    ),
    ("hire", "estimated vs actual cost and margin for a hire", (("hire_id", {"type": int}),)),
    ("job", "estimated vs actual cost for a job", (("job_id", {"type": int}),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("budget-variance", "actuals vs budget by category/month", (("budget_id", {"type": int}),)),
    (
        "budget-forecast",
        "rolling forecast: actuals plus budget",
        (("budget_id", {"type": int}), ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"})),
    ),
    (
        "budget-allocations",
        "budget totals split across yard cost centres",
        (("budget_id", {"type": int}),),
    ),
    ("costing-margin", "hire margins, worst first", (("--limit", {"type": int, "default": 50}),)),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "budget", "budgets and cost-centre allocations", _BUDGET_COMMANDS)
    add_group(sub, "costing", "job costing and margins", _COSTING_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("budget", "create"): lambda db, args, actor: create_budget(
        db,
        actor=actor(args),
        name=args.name,
        start_month=args.start_month,
        months=args.months,
        notes=args.notes,
    ),
    ("budget", "show"): lambda db, args, actor: get_budget(db, args.budget_id),
    ("budget", "list"): lambda db, args, actor: list_budgets(db, status=args.status),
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
    ("budget", "allocate"): lambda db, args, actor: set_allocation(
        db,
        actor=actor(args),
        budget_id=args.budget_id,
        yard_id=args.yard_id,
        allocation_bp=args.bp,
    ),
    ("budget", "activate"): lambda db, args, actor: activate_budget(
        db, actor=actor(args), budget_id=args.budget_id
    ),
    ("budget", "close"): lambda db, args, actor: close_budget(
        db, actor=actor(args), budget_id=args.budget_id
    ),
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
    ("costing", "hire"): lambda db, args, actor: hire_costing(db, args.hire_id),
    ("costing", "job"): lambda db, args, actor: job_costing(db, args.job_id),
    ("report", "budget-variance"): lambda db, args, actor: variance_report(db, args.budget_id),
    ("report", "budget-forecast"): lambda db, args, actor: forecast_report(
        db, args.budget_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "budget-allocations"): lambda db, args, actor: allocation_report(db, args.budget_id),
    ("report", "costing-margin"): lambda db, args, actor: margin_report(db, limit=args.limit),
}

dispatch = make_dispatch(_HANDLERS)
