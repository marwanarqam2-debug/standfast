"""Budget actuals, variance, rolling forecast and yard allocations.

Actuals are operational, not accounting: each category names its
source so the number can be traced back to records.

* ``hire_revenue`` -- issued invoices by issued month, subtotal
  (ex-tax, deposit is not revenue), less credit notes by their
  issued month. Draft and void invoices never count.
* ``transport_revenue`` -- completed deliveries by scheduled month
  at their snapped tariff charge. If transport is also invoiced as
  a manual line this double-counts; budget one or the other.
* ``labour`` -- approved/paid timesheet entries by entry month at
  their snapshotted cost.
* ``fuel`` -- fuel logs by logged month.
* ``repairs`` -- completed/scrapped repair orders by completed
  month at total cost.
* ``cross_hire`` -- each order's period cost (received units x
  weekly rate x chargeable weeks) spread over its period by
  overlapping days, half-up per month.
* ``subcontractors`` -- approved/paid subcontractor invoices by
  received month.
* ``purchases`` -- purchase orders sent in the month (not draft or
  cancelled) at subtotal ex-tax.
* ``other_revenue`` / ``other_cost`` -- no operational feed; actual
  is reported as ``None`` with ``actual_measured`` false, never as
  a measured zero.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.billing import chargeable_weeks
from standfast.budgets import BUDGET_CATEGORIES, category_kind, get_budget, month_of
from standfast.store import Database, Row, fetch_all

_MEASURED = frozenset(
    {
        "hire_revenue",
        "transport_revenue",
        "labour",
        "fuel",
        "repairs",
        "cross_hire",
        "subcontractors",
        "purchases",
    }
)

# One set-based query per measured category: (category, sql) where the
# sql yields (month, cents) rows for months in [first, last].
_ACTUAL_QUERIES: tuple[tuple[str, str], ...] = (
    (
        "hire_revenue",
        "SELECT substr(issued_on, 1, 7) AS month, SUM(subtotal_cents) AS cents"
        " FROM invoices WHERE status = 'issued'"
        " AND substr(issued_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "transport_revenue",
        "SELECT substr(scheduled_date, 1, 7) AS month, SUM(charge_cents) AS cents"
        " FROM deliveries WHERE status = 'delivered'"
        " AND substr(scheduled_date, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "labour",
        "SELECT substr(e.entry_date, 1, 7) AS month, SUM(e.cost_cents) AS cents"
        " FROM timesheet_entries e JOIN timesheets t ON t.id = e.timesheet_id"
        " WHERE t.status IN ('approved', 'paid')"
        " AND substr(e.entry_date, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "fuel",
        "SELECT substr(logged_on, 1, 7) AS month, SUM(cost_cents) AS cents"
        " FROM fuel_logs WHERE substr(logged_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "repairs",
        "SELECT substr(completed_on, 1, 7) AS month, SUM(total_cost_cents) AS cents"
        " FROM repair_orders WHERE status IN ('completed', 'scrapped')"
        " AND completed_on IS NOT NULL"
        " AND substr(completed_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "subcontractors",
        "SELECT substr(received_on, 1, 7) AS month, SUM(amount_cents) AS cents"
        " FROM subcontractor_invoices WHERE status IN ('approved', 'paid')"
        " AND substr(received_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
    (
        "purchases",
        "SELECT substr(sent_on, 1, 7) AS month, SUM(subtotal_cents) AS cents"
        " FROM purchase_orders WHERE status NOT IN ('draft', 'cancelled')"
        " AND sent_on IS NOT NULL"
        " AND substr(sent_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
    ),
)


def _half_up(value: Fraction) -> int:
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def _cross_hire_actuals(conn: sqlite3.Connection, months: list[str]) -> dict[str, int]:
    totals: dict[str, int] = {}
    rows = fetch_all(
        conn,
        "SELECT received_quantity, weekly_rate_cents, period_from, period_to"
        " FROM cross_hire_orders WHERE status != 'cancelled' AND received_quantity > 0",
    )
    for row in rows:
        start = date.fromisoformat(str(row["period_from"]))
        end = date.fromisoformat(str(row["period_to"]))
        weeks = chargeable_weeks(start, end)
        period_cost = int(row["received_quantity"]) * int(row["weekly_rate_cents"]) * weeks
        span_days = max(1, (end - start).days)
        for month in months:
            month_start = date(int(month[:4]), int(month[5:7]), 1)
            month_end = (
                date(month_start.year + 1, 1, 1)
                if month_start.month == 12
                else date(month_start.year, month_start.month + 1, 1)
            )
            overlap = (min(end, month_end) - max(start, month_start)).days
            if overlap > 0:
                share = _half_up(Fraction(period_cost * overlap, span_days))
                totals[month] = totals.get(month, 0) + share
    return totals


def actuals_by_category_month(db: Database, months: list[str]) -> dict[tuple[str, str], int | None]:
    """Measured actual cents per (category, month); None when unmeasured."""
    result: dict[tuple[str, str], int | None] = {
        (category, month): (0 if category in _MEASURED else None)
        for category in BUDGET_CATEGORIES
        for month in months
    }
    if not months:
        return result
    first, last = months[0], months[-1]
    with db.read() as conn:
        for category, sql in _ACTUAL_QUERIES:
            for row in fetch_all(conn, sql, (first, last)):
                result[(category, str(row["month"]))] = int(row["cents"] or 0)
        # Credit notes reduce hire revenue in their own issued month.
        for row in fetch_all(
            conn,
            "SELECT substr(issued_on, 1, 7) AS month, SUM(amount_cents) AS cents"
            " FROM credit_notes WHERE substr(issued_on, 1, 7) BETWEEN ? AND ? GROUP BY month",
            (first, last),
        ):
            key = ("hire_revenue", str(row["month"]))
            result[key] = int(result[key] or 0) - int(row["cents"] or 0)
        for month, cents in _cross_hire_actuals(conn, months).items():
            result[("cross_hire", month)] = cents
    return result


def variance_report(db: Database, budget_id: int) -> Row:
    """Budget vs actual per category/month, with kind totals."""
    budget = get_budget(db, budget_id)
    months: list[str] = budget["months_list"]
    actuals = actuals_by_category_month(db, months)
    planned = {
        (str(line["category"]), str(line["month"])): int(line["amount_cents"])
        for line in budget["lines"]
    }
    rows: list[Row] = []
    totals: dict[str, dict[str, int]] = {
        kind: {"budget_cents": 0, "actual_cents": 0} for kind in ("revenue", "cost")
    }
    for category in BUDGET_CATEGORIES:
        kind = category_kind(category)
        for month in months:
            budget_cents = planned.get((category, month), 0)
            actual = actuals[(category, month)]
            if budget_cents == 0 and not actual:
                continue
            variance = None if actual is None else actual - budget_cents
            rows.append(
                {
                    "category": category,
                    "kind": kind,
                    "month": month,
                    "budget_cents": budget_cents,
                    "actual_cents": actual,
                    "actual_measured": actual is not None,
                    "variance_cents": variance,
                    "variance_bp": (
                        None
                        if variance is None or budget_cents == 0
                        else _half_up(Fraction(variance * 10000, budget_cents))
                    ),
                    "favourable": (
                        None
                        if variance is None
                        else (variance >= 0 if kind == "revenue" else variance <= 0)
                    ),
                }
            )
            totals[kind]["budget_cents"] += budget_cents
            totals[kind]["actual_cents"] += actual or 0
    for kind_totals in totals.values():
        kind_totals["variance_cents"] = kind_totals["actual_cents"] - kind_totals["budget_cents"]
    return {
        "budget_id": budget_id,
        "reference": budget["reference"],
        "status": budget["status"],
        "months": months,
        "rows": rows,
        "totals": totals,
        "budget_surplus_cents": totals["revenue"]["budget_cents"] - totals["cost"]["budget_cents"],
        "actual_surplus_cents": totals["revenue"]["actual_cents"] - totals["cost"]["actual_cents"],
    }


def forecast_report(db: Database, budget_id: int, *, as_of: date) -> Row:
    """Rolling forecast: elapsed actuals + remaining budget, and run-rate.

    Elapsed means budget months up to and including ``as_of``'s month.
    The run-rate column annualises the elapsed actual average over
    the whole budget; with no elapsed months it is ``None``, not a
    guess dressed as a number.
    """
    budget = get_budget(db, budget_id)
    months: list[str] = budget["months_list"]
    elapsed = [month for month in months if month <= month_of(as_of)]
    remaining = [month for month in months if month > month_of(as_of)]
    actuals = actuals_by_category_month(db, months)
    planned = {
        (str(line["category"]), str(line["month"])): int(line["amount_cents"])
        for line in budget["lines"]
    }
    rows: list[Row] = []
    for category in BUDGET_CATEGORIES:
        budget_total = sum(planned.get((category, month), 0) for month in months)
        actual_elapsed = sum(actuals[(category, month)] or 0 for month in elapsed)
        budget_remaining = sum(planned.get((category, month), 0) for month in remaining)
        if budget_total == 0 and actual_elapsed == 0:
            continue
        rows.append(
            {
                "category": category,
                "kind": category_kind(category),
                "budget_total_cents": budget_total,
                "actual_elapsed_cents": actual_elapsed,
                "budget_remaining_cents": budget_remaining,
                "forecast_cents": actual_elapsed + budget_remaining,
                "run_rate_forecast_cents": (
                    None
                    if not elapsed
                    else _half_up(Fraction(actual_elapsed * len(months), len(elapsed)))
                ),
            }
        )
    return {
        "budget_id": budget_id,
        "reference": budget["reference"],
        "as_of": as_of.isoformat(),
        "elapsed_months": elapsed,
        "remaining_months": remaining,
        "rows": rows,
    }


def allocation_report(db: Database, budget_id: int) -> Row:
    """Split budget totals across yards by allocation share, exact cents.

    Shares floor, then leftover cents go to the largest fractional
    remainders (ties by yard name), so at 100% allocated the shares
    sum to the total exactly. Below 100%, the unallocated remainder
    is reported, never silently spread.
    """
    budget = get_budget(db, budget_id)
    allocations: list[Row] = budget["allocations"]
    totals: dict[str, int] = {
        "revenue_cents": int(budget["total_revenue_cents"]),
        "cost_cents": int(budget["total_cost_cents"]),
    }
    rows: list[Row] = []
    for allocation in allocations:
        rows.append(
            {
                "yard_id": allocation["yard_id"],
                "yard_name": allocation["yard_name"],
                "allocation_bp": int(allocation["allocation_bp"]),
            }
        )
    for key, total in list(totals.items()):
        exact = [Fraction(total * int(row["allocation_bp"]), 10000) for row in rows]
        shares = [value.numerator // value.denominator for value in exact]
        allocated_bp = sum(int(row["allocation_bp"]) for row in rows)
        target = _half_up(Fraction(total * allocated_bp, 10000)) if rows else 0
        leftover = target - sum(shares)
        order = sorted(
            range(len(rows)),
            key=lambda i: (-(exact[i] - shares[i]), str(rows[i]["yard_name"])),
        )
        for index in order[:leftover]:
            shares[index] += 1
        for row, share in zip(rows, shares, strict=True):
            row[key] = share
        totals[f"unallocated_{key}"] = total - sum(shares)
    return {
        "budget_id": budget_id,
        "reference": budget["reference"],
        "allocated_bp": sum(int(row["allocation_bp"]) for row in rows),
        "rows": rows,
        "totals": totals,
    }
