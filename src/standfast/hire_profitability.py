"""Hire profitability: the full cost stack against hire revenue.

Job costing compares actuals with estimates; this answers the
other question -- did the hire make money, and which element ate
it? Revenue uses the costing definition (live invoice subtotal
less credit notes, else hire lines over chargeable weeks,
labelled either way) so the two reports never disagree.

Cost elements, each traceable: labour, transport (transfer
price, labelled), cross-hire, subcontract and damage from job
costing's actuals; waiver net cost (claim offsets minus
premiums, negative when cover was profitable -- premiums count
active and cancelled alike, matching the waiver income report);
and a depreciation share. The share method is stated in every
result: depreciation entries for assets linked to the hire's
components, for months overlapping the hire, prorated by
overlap days in the month and by hire quantity over asset
quantity (capped at the whole asset), exact Fraction arithmetic
rounded half-up once at the end. Assets not linked to a
component contribute nothing -- allocating vehicle depreciation
to hires by guesswork would be worse than stating the boundary.
"""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date
from fractions import Fraction

from standfast.errors import NotFoundError, ValidationError
from standfast.job_costing import actual_elements, hire_revenue
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, fetch_one

DEPRECIATION_METHOD = (
    "depreciation entries for assets linked to hire components, "
    "months overlapping the hire, prorated by overlap days and "
    "hire quantity over asset quantity (capped at 1), exact "
    "fractions rounded half-up once"
)
ELEMENTS = (
    "labour",
    "transport",
    "cross_hire",
    "subcontract",
    "damage",
    "waiver_net",
    "depreciation",
)


def _waiver_net(conn: sqlite3.Connection, hire_id: int) -> tuple[int, int]:
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(premium_cents), 0) AS premium_cents"
        " FROM hire_waivers WHERE hire_id = ?",
        (hire_id,),
    )
    premium = int(row["premium_cents"]) if row else 0
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(c.offset_cents), 0) AS offset_cents"
        " FROM waiver_claims c JOIN hire_waivers w ON w.id = c.hire_waiver_id"
        " WHERE w.hire_id = ?",
        (hire_id,),
    )
    offset = int(row["offset_cents"]) if row else 0
    return premium, offset


def _depreciation_share(conn: sqlite3.Connection, hire: Row) -> int:
    start = date.fromisoformat(str(hire["start_date"]))
    end = date.fromisoformat(str(hire["actual_end_date"] or hire["expected_end_date"]))
    quantities = {
        int(row["component_id"]): int(row["quantity"])
        for row in fetch_all(
            conn,
            "SELECT component_id, SUM(quantity) AS quantity FROM hire_lines"
            " WHERE hire_id = ? GROUP BY component_id",
            (int(hire["id"]),),
        )
    }
    if not quantities:
        return 0
    entries = fetch_all(
        conn,
        "SELECT d.period_month, d.amount_cents, a.component_id,"
        " a.quantity AS asset_quantity"
        " FROM depreciation_entries d JOIN assets a ON a.id = d.asset_id"
        " WHERE a.component_id IS NOT NULL"
        " AND d.period_month >= ? AND d.period_month <= ?",
        (start.isoformat()[:7], end.isoformat()[:7]),
    )
    total = Fraction(0)
    for entry in entries:
        component_id = int(entry["component_id"])
        if component_id not in quantities:
            continue
        year, month = (int(part) for part in str(entry["period_month"]).split("-"))
        month_start = date(year, month, 1)
        month_days = calendar.monthrange(year, month)[1]
        month_end = date(year, month, month_days)
        overlap_days = (min(end, month_end) - max(start, month_start)).days + 1
        if overlap_days <= 0:
            continue
        quantity_share = min(
            Fraction(quantities[component_id], int(entry["asset_quantity"])),
            Fraction(1),
        )
        total += (
            Fraction(int(entry["amount_cents"]))
            * Fraction(overlap_days, month_days)
            * quantity_share
        )
    return round_half_up(total)


def _profitability(conn: sqlite3.Connection, hire: Row) -> Row:
    hire_id = int(hire["id"])
    revenue, basis = hire_revenue(conn, hire)
    actual = actual_elements(conn, hire_id=hire_id, job_id=None)
    premium, offset = _waiver_net(conn, hire_id)
    elements = {
        **actual,
        "waiver_net": offset - premium,
        "depreciation": _depreciation_share(conn, hire),
    }
    total_cost = sum(elements.values())
    margin = revenue - total_cost
    largest = max(ELEMENTS, key=lambda element: elements[element])
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "customer_id": int(hire["customer_id"]),
        "customer_name": hire["customer_name"],
        "status": hire["status"],
        "start_date": hire["start_date"],
        "revenue_cents": revenue,
        "revenue_basis": basis,
        "elements": [{"element": element, "cost_cents": elements[element]} for element in ELEMENTS],
        "waiver_premium_cents": premium,
        "waiver_offset_cents": offset,
        "depreciation_method": DEPRECIATION_METHOD,
        "total_cost_cents": total_cost,
        "margin_cents": margin,
        "margin_bp": (round_half_up(Fraction(margin * 10000, revenue)) if revenue else None),
        "largest_cost_element": largest if elements[largest] > 0 else None,
        "loss_making": margin < 0,
    }


_HIRE_SELECT = (
    "SELECT h.*, cu.name AS customer_name FROM hires h JOIN customers cu ON cu.id = h.customer_id"
)


def hire_profitability(db: Database, hire_id: int) -> Row:
    with db.read() as conn:
        hire = fetch_one(conn, _HIRE_SELECT + " WHERE h.id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        return _profitability(conn, hire)


def _all_profitability(db: Database, *, date_from: date | None, date_to: date | None) -> list[Row]:
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    with db.read() as conn:
        hires = fetch_all(
            conn,
            _HIRE_SELECT + " WHERE h.status NOT IN ('draft', 'cancelled')"
            " AND (? IS NULL OR h.start_date >= ?)"
            " AND (? IS NULL OR h.start_date <= ?)"
            " ORDER BY h.id",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
        return [_profitability(conn, hire) for hire in hires]


def margin_distribution(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> Row:
    """Margin bp distribution over hires starting in the period.

    Buckets are margin basis points of revenue; hires with no
    revenue have no margin bp and are counted separately, never
    bucketed as zero.
    """
    rows = _all_profitability(db, date_from=date_from, date_to=date_to)
    buckets = [
        ("below_-5000bp", None, -5000),
        ("-5000_to_-1bp", -5000, 0),
        ("0_to_999bp", 0, 1000),
        ("1000_to_2499bp", 1000, 2500),
        ("2500_to_4999bp", 2500, 5000),
        ("5000bp_and_above", 5000, None),
    ]
    counts = []
    for label, low, high in buckets:
        count = sum(
            1
            for row in rows
            if row["margin_bp"] is not None
            and (low is None or int(row["margin_bp"]) >= low)
            and (high is None or int(row["margin_bp"]) < high)
        )
        counts.append({"bucket": label, "hires": count})
    margins = sorted(int(row["margin_cents"]) for row in rows)
    median = None
    if margins:
        middle = len(margins) // 2
        median = (
            margins[middle]
            if len(margins) % 2
            else round_half_up(Fraction(margins[middle - 1] + margins[middle], 2))
        )
    return {
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "hire_count": len(rows),
        "no_revenue_count": sum(1 for row in rows if row["margin_bp"] is None),
        "loss_making_count": sum(1 for row in rows if row["loss_making"]),
        "buckets": counts,
        "total_revenue_cents": sum(int(row["revenue_cents"]) for row in rows),
        "total_cost_cents": sum(int(row["total_cost_cents"]) for row in rows),
        "total_margin_cents": sum(int(row["margin_cents"]) for row in rows),
        "median_margin_cents": median,
    }


def loss_making_hires(
    db: Database,
    *,
    limit: int = 50,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Row:
    """Loss-making hires worst first, largest cost element named."""
    if not 1 <= limit <= 500:
        raise ValidationError("limit must be between 1 and 500", code="limit_invalid")
    rows = [
        row
        for row in _all_profitability(db, date_from=date_from, date_to=date_to)
        if row["loss_making"]
    ]
    rows.sort(key=lambda row: (int(row["margin_cents"]), int(row["hire_id"])))
    return {
        "hires": rows[:limit],
        "loss_making_count": len(rows),
        "total_loss_cents": sum(int(row["margin_cents"]) for row in rows),
    }


def customer_profitability(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> Row:
    """Per-customer roll-up of hire profitability, worst margin first."""
    rows = _all_profitability(db, date_from=date_from, date_to=date_to)
    by_customer: dict[int, Row] = {}
    for row in rows:
        customer = by_customer.setdefault(
            int(row["customer_id"]),
            {
                "customer_id": int(row["customer_id"]),
                "customer_name": row["customer_name"],
                "hires": 0,
                "loss_making_hires": 0,
                "revenue_cents": 0,
                "total_cost_cents": 0,
                "margin_cents": 0,
            },
        )
        customer["hires"] += 1
        customer["loss_making_hires"] += 1 if row["loss_making"] else 0
        customer["revenue_cents"] += int(row["revenue_cents"])
        customer["total_cost_cents"] += int(row["total_cost_cents"])
        customer["margin_cents"] += int(row["margin_cents"])
    customers = sorted(
        by_customer.values(),
        key=lambda row: (int(row["margin_cents"]), int(row["customer_id"])),
    )
    for customer in customers:
        revenue = int(customer["revenue_cents"])
        customer["margin_bp"] = (
            round_half_up(Fraction(int(customer["margin_cents"]) * 10000, revenue))
            if revenue
            else None
        )
    return {
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "customers": customers,
        "customer_count": len(customers),
        "total_margin_cents": sum(int(row["margin_cents"]) for row in customers),
    }
