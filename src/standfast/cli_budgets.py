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
from standfast.cli_args import Handler, date_or_today, make_dispatch
from standfast.job_costing import hire_costing, job_costing, margin_report, set_cost_estimate
from standfast.money import parse_money

_CATEGORIES = [*REVENUE_CATEGORIES, *COST_CATEGORIES]


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    budget = sub.add_parser("budget", help="budgets and cost-centre allocations").add_subparsers(
        dest="subcommand", required=True
    )
    create = budget.add_parser("create", help="create a draft budget")
    create.add_argument("--name", required=True)
    create.add_argument("--start-month", required=True, help="YYYY-MM")
    create.add_argument("--months", type=int, default=12)
    create.add_argument("--notes")
    show = budget.add_parser("show", help="show a budget with lines and allocations")
    show.add_argument("budget_id", type=int)
    listing = budget.add_parser("list", help="list budgets with totals")
    listing.add_argument("--status", choices=["draft", "active", "closed"])
    line = budget.add_parser("line", help="set one category/month amount (draft only)")
    line.add_argument("budget_id", type=int)
    line.add_argument("--category", required=True, choices=_CATEGORIES)
    line.add_argument("--month", required=True, help="YYYY-MM")
    line.add_argument("--amount", required=True, help="decimal amount")
    line.add_argument("--notes")
    spread = budget.add_parser("spread", help="spread a total evenly across the months")
    spread.add_argument("budget_id", type=int)
    spread.add_argument("--category", required=True, choices=_CATEGORIES)
    spread.add_argument("--total", required=True, help="decimal amount")
    allocate = budget.add_parser("allocate", help="set a yard cost-centre share in bp")
    allocate.add_argument("budget_id", type=int)
    allocate.add_argument("--yard-id", type=int, required=True)
    allocate.add_argument("--bp", type=int, required=True, help="0 removes the share")
    for name, help_text in (
        ("activate", "activate a draft budget (needs at least one line)"),
        ("close", "close an active budget"),
    ):
        command = budget.add_parser(name, help=help_text)
        command.add_argument("budget_id", type=int)

    costing = sub.add_parser("costing", help="job costing and margins").add_subparsers(
        dest="subcommand", required=True
    )
    estimate = costing.add_parser("estimate", help="set the cost estimate for a hire or job")
    estimate.add_argument("--hire-id", type=int)
    estimate.add_argument("--job-id", type=int)
    estimate.add_argument("--labour", default="0", help="decimal amount")
    estimate.add_argument("--transport", default="0", help="decimal amount")
    estimate.add_argument("--materials", default="0", help="decimal amount")
    estimate.add_argument("--other", default="0", help="decimal amount")
    estimate.add_argument("--notes")
    hire = costing.add_parser("hire", help="estimated vs actual cost and margin for a hire")
    hire.add_argument("hire_id", type=int)
    job = costing.add_parser("job", help="estimated vs actual cost for a job")
    job.add_argument("job_id", type=int)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    variance = report.add_parser("budget-variance", help="actuals vs budget by category/month")
    variance.add_argument("budget_id", type=int)
    forecast = report.add_parser("budget-forecast", help="rolling forecast: actuals plus budget")
    forecast.add_argument("budget_id", type=int)
    forecast.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    allocations = report.add_parser(
        "budget-allocations", help="budget totals split across yard cost centres"
    )
    allocations.add_argument("budget_id", type=int)
    margin = report.add_parser("costing-margin", help="hire margins, worst first")
    margin.add_argument("--limit", type=int, default=50)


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
