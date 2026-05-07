"""Stock, credit and pricing rechecks for extension requests.

Split from :mod:`standfast.extensions` at the check seam: these
three questions -- can the physical fleet cover the lines, does
the customer credit limit cover the longer hire, and what do the
snapshotted vs re-resolved rates charge -- are asked at creation,
at decision and again at apply, and their rules are stated once
here.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.billing import chargeable_weeks
from standfast.errors import ConflictError
from standfast.hires import _lines, check_hire_credit
from standfast.money import basis_points
from standfast.pricing_resolve import resolve_rate
from standfast.store import Row, fetch_required

__all__ = ["credit_ok", "pricing", "stock_shortfalls"]


def stock_shortfalls(conn: sqlite3.Connection, hire_id: int) -> list[Row]:
    """Lines whose outstanding units exceed the physical fleet."""
    shortfalls: list[Row] = []
    for line in _lines(conn, hire_id):
        fleet = fetch_required(
            conn,
            "SELECT stock_total - stock_damaged - stock_lost - stock_quarantined"
            " AS owned, (SELECT COALESCE(SUM(received_quantity - returned_quantity"
            " - written_off_quantity), 0) FROM cross_hire_orders"
            " WHERE component_id = components.id"
            " AND status IN ('part_received', 'received', 'part_returned'))"
            " AS cross_hired FROM components WHERE id = ?",
            (line["component_id"],),
        )
        physical = int(fleet["owned"]) + int(fleet["cross_hired"])
        outstanding = int(line["outstanding"])
        if outstanding > physical:
            shortfalls.append(
                {
                    "sku": line["sku"],
                    "outstanding": outstanding,
                    "physical_fleet": physical,
                    "shortfall": outstanding - physical,
                }
            )
    return shortfalls


def credit_ok(conn: sqlite3.Connection, hire: Row, end: date) -> bool:
    """Whether the extension passes the reservation credit check."""
    if hire["status"] not in ("reserved", "on_hire"):
        return True
    try:
        check_hire_credit(conn, hire, end=end)
    except ConflictError:
        return False
    return True


def pricing(conn: sqlite3.Connection, hire: Row, *, requested_on: date, requested_end: date) -> Row:
    """Snapshotted vs re-resolved weekly totals and the exact charge."""
    lines = _lines(conn, int(hire["id"]))
    weekly_total = sum(int(line["quantity"]) * int(line["weekly_rate_cents"]) for line in lines)
    start = date.fromisoformat(str(hire["start_date"]))
    current_end = date.fromisoformat(str(hire["expected_end_date"]))
    extra_weeks = chargeable_weeks(start, requested_end) - chargeable_weeks(start, current_end)
    weeks = chargeable_weeks(start, requested_end)
    reresolved = 0
    for line in lines:
        component = fetch_required(
            conn, "SELECT * FROM components WHERE id = ?", (line["component_id"],)
        )
        resolved = resolve_rate(
            conn,
            customer_id=int(hire["customer_id"]),
            component=component,
            on_date=requested_on,
            weeks=weeks,
        )
        reresolved += int(line["quantity"]) * int(resolved["weekly_rate_cents"])
    return {
        "extra_weeks": extra_weeks,
        "weekly_total_cents": weekly_total,
        "extension_charge_cents": extra_weeks * weekly_total,
        "reresolved_weekly_total_cents": reresolved,
        "rate_variance_bp": basis_points(reresolved - weekly_total, weekly_total),
    }
