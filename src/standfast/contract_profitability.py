"""Contract profitability: did the framework agreement make money?

Per-hire profitability answers for one hire; a framework contract
is a portfolio of hires plus a rebate promise. This rolls the
hires linked to the contract through the same cost stack (labour,
transport, cross-hire, subcontract, damage, waiver net,
depreciation share -- see :mod:`standfast.hire_profitability`)
and then subtracts the rebate actually accrued for periods inside
the window. Allocation, stated in every result:

* damage and waiver net are already hire cost elements, counted
  once, on the hire that incurred them;
* rebate counts only frozen accruals whose period lies inside
  the window -- a preview of unaccrued rebate is reported beside
  the margin, never inside it, so accruing later cannot restate
  a margin already reported;
* hires are the non-draft, non-cancelled hires linked to the
  contract starting inside the window (default: the whole term).

Renewal inputs combine margin, commitment pace and time to expiry
into a stated, deterministic recommendation. It is decision
support with its reasons attached, not a decision: the thresholds
are in the result so a human can disagree with them knowingly.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.contract_reports import commitment_report, rebate_preview
from standfast.contracts import contract_row, derived_status
from standfast.errors import ValidationError
from standfast.hire_profitability import ELEMENTS, profitability_row
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, fetch_required
from standfast.validate import require_choice, require_date_range

ALLOCATION = (
    "hire cost elements counted once on their hire (damage and "
    "waiver net included); rebate counts frozen accruals with "
    "periods inside the window only; unaccrued rebate preview is "
    "reported beside the margin, never inside it"
)
RENEWAL_THRESHOLDS = {
    "renew_margin_bp": 1500,
    "renegotiate_margin_bp": 0,
    "expiry_horizon_days": 90,
}
COHORTS = ("status", "start_year", "customer")


def _window(contract: Row, period_start: date | None, period_end: date | None) -> tuple[date, date]:
    start = period_start or date.fromisoformat(str(contract["starts_on"]))
    end = period_end or date.fromisoformat(str(contract["ends_on"]))
    require_date_range(start, end, start_field="period start", end_field="period end")
    return start, end


def _contract_hires(
    conn: sqlite3.Connection, contract_id: int, start: date, end: date
) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT h.*, cu.name AS customer_name FROM hires h"
        " JOIN customers cu ON cu.id = h.customer_id"
        " WHERE h.contract_id = ? AND h.status NOT IN ('draft', 'cancelled')"
        " AND h.start_date >= ? AND h.start_date <= ? ORDER BY h.id",
        (contract_id, start.isoformat(), end.isoformat()),
    )


def _accrued_rebate(conn: sqlite3.Connection, contract_id: int, start: date, end: date) -> Row:
    return fetch_required(
        conn,
        "SELECT COALESCE(SUM(rebate_cents), 0) AS rebate_cents,"
        " COALESCE(SUM(CASE WHEN status = 'credited' THEN rebate_cents END), 0)"
        "   AS credited_cents,"
        " COUNT(*) AS accrual_count"
        " FROM contract_rebate_accruals"
        " WHERE contract_id = ? AND period_start >= ? AND period_end <= ?",
        (contract_id, start.isoformat(), end.isoformat()),
    )


def contract_profitability(
    db: Database,
    *,
    contract_id: int,
    period_start: date | None = None,
    period_end: date | None = None,
) -> Row:
    """Revenue, cost stack, accrued rebate and margin for one contract."""
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
        start, end = _window(contract, period_start, period_end)
        hires = _contract_hires(conn, contract_id, start, end)
        rows = [profitability_row(conn, hire) for hire in hires]
        rebate = _accrued_rebate(conn, contract_id, start, end)
    preview = rebate_preview(db, contract_id=contract_id, period_start=start, period_end=end)
    revenue = sum(int(row["revenue_cents"]) for row in rows)
    elements = {
        element: sum(
            int(item["cost_cents"])
            for row in rows
            for item in row["elements"]
            if item["element"] == element
        )
        for element in ELEMENTS
    }
    hire_cost = sum(elements.values())
    rebate_cents = int(rebate["rebate_cents"])
    total_cost = hire_cost + rebate_cents
    margin = revenue - total_cost
    return {
        "contract_id": contract_id,
        "reference": contract["reference"],
        "customer_id": int(contract["customer_id"]),
        "customer_name": contract["customer_name"],
        "title": contract["title"],
        "derived_status": derived_status(contract, end),
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "hire_count": len(rows),
        "loss_making_hires": sum(1 for row in rows if row["loss_making"]),
        "revenue_cents": revenue,
        "elements": [{"element": element, "cost_cents": elements[element]} for element in ELEMENTS],
        "waiver_premium_cents": sum(int(row["waiver_premium_cents"]) for row in rows),
        "waiver_offset_cents": sum(int(row["waiver_offset_cents"]) for row in rows),
        "hire_cost_cents": hire_cost,
        "rebate_accrued_cents": rebate_cents,
        "rebate_credited_cents": int(rebate["credited_cents"]),
        "rebate_accrual_count": int(rebate["accrual_count"]),
        "rebate_preview_cents": int(preview["rebate_cents"]),
        "total_cost_cents": total_cost,
        "margin_cents": margin,
        "margin_bp": (round_half_up(Fraction(margin * 10_000, revenue)) if revenue else None),
        "allocation": ALLOCATION,
        "hires": rows,
    }


def contract_profitability_list(
    db: Database,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
) -> Row:
    """Every contract's margin, worst first (hires omitted)."""
    if (period_start is None) != (period_end is None):
        raise ValidationError(
            "period start and end must be given together", code="period_incomplete"
        )
    if period_start is not None and period_end is not None:
        require_date_range(
            period_start, period_end, start_field="period start", end_field="period end"
        )
    with db.read() as conn:
        contract_ids = [
            int(row["id"]) for row in fetch_all(conn, "SELECT id FROM contracts ORDER BY id")
        ]
    rows = []
    for contract_id in contract_ids:
        result = contract_profitability(
            db, contract_id=contract_id, period_start=period_start, period_end=period_end
        )
        result.pop("hires")
        rows.append(result)
    rows.sort(key=lambda row: (int(row["margin_cents"]), int(row["contract_id"])))
    return {
        "contracts": rows,
        "contract_count": len(rows),
        "total_revenue_cents": sum(int(row["revenue_cents"]) for row in rows),
        "total_margin_cents": sum(int(row["margin_cents"]) for row in rows),
    }


def renewal_inputs(db: Database, *, contract_id: int, as_of: date) -> Row:
    """Margin, pace and expiry combined into a stated recommendation."""
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
    profit = contract_profitability(db, contract_id=contract_id)
    commitment = commitment_report(db, contract_id=contract_id, as_of=as_of)
    ends = date.fromisoformat(str(contract["ends_on"]))
    days_to_expiry = (ends - as_of).days
    margin_bp = profit["margin_bp"]
    reasons: list[str] = []
    if int(profit["hire_count"]) == 0 or margin_bp is None:
        recommendation = "insufficient_data"
        reasons.append("no revenue-bearing hires under the contract yet")
    elif int(margin_bp) < RENEWAL_THRESHOLDS["renegotiate_margin_bp"]:
        recommendation = "do_not_renew_on_current_terms"
        reasons.append(f"margin {margin_bp}bp is below break-even")
    elif int(margin_bp) < RENEWAL_THRESHOLDS["renew_margin_bp"]:
        recommendation = "renegotiate"
        reasons.append(
            f"margin {margin_bp}bp is under the "
            f"{RENEWAL_THRESHOLDS['renew_margin_bp']}bp renewal threshold"
        )
    else:
        recommendation = "renew"
        reasons.append(f"margin {margin_bp}bp clears the renewal threshold")
    if commitment["pace"] == "behind":
        reasons.append("spend is behind commitment pace")
        if recommendation == "renew":
            recommendation = "renegotiate"
    elif commitment["pace"] == "ahead":
        reasons.append("spend is ahead of commitment pace")
    if days_to_expiry < 0:
        reasons.append(f"term ended {-days_to_expiry} day(s) ago")
    elif days_to_expiry <= RENEWAL_THRESHOLDS["expiry_horizon_days"]:
        reasons.append(f"term ends in {days_to_expiry} day(s); decide now")
    if int(profit["loss_making_hires"]) > 0:
        reasons.append(
            f"{profit['loss_making_hires']} of {profit['hire_count']} hire(s) lost money"
        )
    return {
        "contract_id": contract_id,
        "reference": contract["reference"],
        "customer_name": contract["customer_name"],
        "derived_status": derived_status(contract, as_of),
        "as_of": as_of.isoformat(),
        "ends_on": contract["ends_on"],
        "days_to_expiry": days_to_expiry,
        "hire_count": profit["hire_count"],
        "loss_making_hires": profit["loss_making_hires"],
        "revenue_cents": profit["revenue_cents"],
        "margin_cents": profit["margin_cents"],
        "margin_bp": margin_bp,
        "rebate_accrued_cents": profit["rebate_accrued_cents"],
        "commitment_pace": commitment["pace"],
        "spend_basis_points": commitment["spend_basis_points"],
        "time_elapsed_basis_points": commitment["time_elapsed_basis_points"],
        "recommendation": recommendation,
        "reasons": reasons,
        "thresholds": dict(RENEWAL_THRESHOLDS),
    }


def contract_cohorts(db: Database, *, cohort: str = "status", as_of: date) -> Row:
    """Contract margins grouped by status, start year or customer."""
    clean = require_choice(cohort, COHORTS, field="cohort")
    listing = contract_profitability_list(db)
    with db.read() as conn:
        contracts = {
            int(row["id"]): row
            for row in fetch_all(
                conn,
                "SELECT c.*, cu.name AS customer_name FROM contracts c"
                " JOIN customers cu ON cu.id = c.customer_id",
            )
        }
    groups: dict[str, Row] = {}
    for row in listing["contracts"]:
        contract = contracts[int(row["contract_id"])]
        if clean == "status":
            key = derived_status(contract, as_of)
        elif clean == "start_year":
            key = str(contract["starts_on"])[:4]
        else:
            key = str(contract["customer_name"])
        group = groups.setdefault(
            key,
            {
                "cohort": key,
                "contracts": 0,
                "hires": 0,
                "revenue_cents": 0,
                "total_cost_cents": 0,
                "rebate_accrued_cents": 0,
                "margin_cents": 0,
            },
        )
        group["contracts"] += 1
        group["hires"] += int(row["hire_count"])
        group["revenue_cents"] += int(row["revenue_cents"])
        group["total_cost_cents"] += int(row["total_cost_cents"])
        group["rebate_accrued_cents"] += int(row["rebate_accrued_cents"])
        group["margin_cents"] += int(row["margin_cents"])
    cohorts = sorted(groups.values(), key=lambda row: (int(row["margin_cents"]), row["cohort"]))
    for group in cohorts:
        revenue = int(group["revenue_cents"])
        group["margin_bp"] = (
            round_half_up(Fraction(int(group["margin_cents"]) * 10_000, revenue))
            if revenue
            else None
        )
    return {
        "cohort_by": clean,
        "as_of": as_of.isoformat(),
        "cohorts": cohorts,
        "cohort_count": len(cohorts),
        "total_margin_cents": sum(int(group["margin_cents"]) for group in cohorts),
    }
