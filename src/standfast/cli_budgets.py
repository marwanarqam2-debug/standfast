"""CLI commands for budgets, variance/forecast reports and job costing."""

from __future__ import annotations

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
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.hire_profitability import (
    customer_profitability,
    hire_profitability,
    loss_making_hires,
    margin_distribution,
)
from standfast.job_costing import hire_costing, job_costing, margin_report, set_cost_estimate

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
    (
        "profitability",
        "full cost stack and margin for a hire",
        (id_arg("hire_id"),),
    ),
    (
        "margin-distribution",
        "margin bp distribution over hires by start date",
        (("--date-from", {"help": "ISO date"}), ("--date-to", {"help": "ISO date"})),
    ),
    (
        "loss-making",
        "loss-making hires worst first, largest element named",
        (
            int_arg("--limit", default=50),
            ("--date-from", {"help": "ISO date"}),
            ("--date-to", {"help": "ISO date"}),
        ),
    ),
    (
        "customer-profitability",
        "per-customer hire profitability roll-up",
        (("--date-from", {"help": "ISO date"}), ("--date-to", {"help": "ISO date"})),
    ),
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
    (
        "margin-distribution",
        "margin bp distribution over hires by start date",
        (("--date-from", {"help": "ISO date"}), ("--date-to", {"help": "ISO date"})),
    ),
    (
        "loss-making-hires",
        "loss-making hires worst first, largest element named",
        (
            int_arg("--limit", default=50),
            ("--date-from", {"help": "ISO date"}),
            ("--date-to", {"help": "ISO date"}),
        ),
    ),
    (
        "customer-profitability",
        "per-customer hire profitability roll-up",
        (("--date-from", {"help": "ISO date"}), ("--date-to", {"help": "ISO date"})),
    ),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("budget", "create"): bind(create_budget),
    ("budget", "show"): bind(get_budget),
    ("budget", "list"): bind(list_budgets),
    ("budget", "line"): bind(
        set_budget_line, money=("amount_cents",), rename={"amount_cents": "amount"}
    ),
    ("budget", "spread"): bind(
        spread_annual_line, money=("total_cents",), rename={"total_cents": "total"}
    ),
    ("budget", "allocate"): bind(set_allocation, rename={"allocation_bp": "bp"}),
    ("budget", "activate"): bind(activate_budget),
    ("budget", "close"): bind(close_budget),
    ("costing", "estimate"): bind(
        set_cost_estimate,
        money=("labour_cents", "transport_cents", "materials_cents", "other_cents"),
        rename={
            "labour_cents": "labour",
            "transport_cents": "transport",
            "materials_cents": "materials",
            "other_cents": "other",
        },
    ),
    ("costing", "hire"): bind(hire_costing),
    ("costing", "job"): bind(job_costing),
    ("costing", "profitability"): bind(hire_profitability),
    ("costing", "margin-distribution"): bind(margin_distribution, dates=("date_from", "date_to")),
    ("costing", "loss-making"): bind(loss_making_hires, dates=("date_from", "date_to")),
    ("costing", "customer-profitability"): bind(
        customer_profitability, dates=("date_from", "date_to")
    ),
    ("report", "budget-variance"): bind(variance_report),
    ("report", "budget-forecast"): bind(forecast_report, today_dates=("as_of",)),
    ("report", "budget-allocations"): bind(allocation_report),
    ("report", "costing-margin"): bind(margin_report),
    ("report", "margin-distribution"): bind(margin_distribution, dates=("date_from", "date_to")),
    ("report", "loss-making-hires"): bind(loss_making_hires, dates=("date_from", "date_to")),
    ("report", "customer-profitability"): bind(
        customer_profitability, dates=("date_from", "date_to")
    ),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("budget", "budgets and cost-centre allocations", _BUDGET_COMMANDS),
        ("costing", "job costing and margins", _COSTING_COMMANDS),
    ),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
