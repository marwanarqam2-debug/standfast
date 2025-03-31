"""Subcontractor scorecard and preferred-supplier ranking.

The score is documented arithmetic, not a vibe: 400 points for
on-time completion, 300 for defect record, 300 for invoice
accuracy, each leg computed exactly from records and stated
beside the total. A leg with no data is ``null`` and the total
is ``null`` with the missing legs named -- a firm with no
history is unscored, never scored zero or scored perfect.

On-time means completed on the scheduled date: the schema
refuses completion before it, so late is measured in whole days
after. Invoice accuracy uses matched variances only (the
three-way match result), absolute, against the agreed prices of
those same orders, so over- and under-billing cannot cancel.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.store import Database, Row, fetch_all, fetch_one, require_row

DEFECT_DEDUCTIONS = {"minor": 10, "major": 40, "critical": 100}
SCORE_LEGS = ("on_time", "defects", "invoice_accuracy")


def _scorecard(conn: sqlite3.Connection, subcontractor: Row) -> Row:

    sub_id = int(subcontractor["id"])
    orders = (
        fetch_one(
            conn,
            "SELECT COUNT(*) AS completed,"
            " COALESCE(SUM(completed_on = scheduled_date), 0) AS on_time,"
            " COALESCE(SUM(completed_on > scheduled_date), 0) AS late,"
            " COALESCE(SUM(CAST(julianday(completed_on) - julianday(scheduled_date)"
            " AS INTEGER)), 0) AS late_days"
            " FROM subcontractor_work_orders"
            " WHERE subcontractor_id = ? AND status = 'completed'",
            (sub_id,),
        )
        or {}
    )
    completed = int(orders.get("completed") or 0)
    on_time = int(orders.get("on_time") or 0)
    late = int(orders.get("late") or 0)
    late_days = int(orders.get("late_days") or 0)

    defect_rows = fetch_all(
        conn,
        "SELECT severity, status, COUNT(*) AS n FROM subcontractor_defects"
        " WHERE subcontractor_id = ? GROUP BY severity, status",
        (sub_id,),
    )
    defects_by_severity = {"minor": 0, "major": 0, "critical": 0}
    open_defects = 0
    deduction = Fraction(0)
    for row in defect_rows:
        count = int(row["n"])
        defects_by_severity[str(row["severity"])] += count
        if row["status"] == "open":
            open_defects += count
            deduction += DEFECT_DEDUCTIONS[str(row["severity"])] * count
        else:
            deduction += Fraction(DEFECT_DEDUCTIONS[str(row["severity"])] * count, 2)

    invoices = (
        fetch_one(
            conn,
            "SELECT COUNT(*) AS matched,"
            " COALESCE(SUM(ABS(i.match_variance_cents)), 0) AS abs_variance,"
            " COALESCE(SUM(i.match_variance_cents), 0) AS net_variance,"
            " COALESCE(SUM(i.amount_cents), 0) AS invoiced,"
            " COALESCE(SUM(w.agreed_price_cents), 0) AS agreed"
            " FROM subcontractor_invoices i"
            " JOIN subcontractor_work_orders w ON w.id = i.work_order_id"
            " WHERE i.subcontractor_id = ? AND i.match_variance_cents IS NOT NULL"
            " AND i.status != 'rejected'",
            (sub_id,),
        )
        or {}
    )
    matched = int(invoices.get("matched") or 0)
    abs_variance = int(invoices.get("abs_variance") or 0)
    agreed = int(invoices.get("agreed") or 0)

    legs: dict[str, int | None] = {"on_time": None, "defects": None, "invoice_accuracy": None}
    if completed:
        legs["on_time"] = int(Fraction(400 * on_time, completed))
        legs["defects"] = max(0, 300 - int(deduction))
    if matched and agreed:
        ratio = min(Fraction(1), Fraction(abs_variance, agreed))
        legs["invoice_accuracy"] = int(300 * (1 - ratio))
    missing = [leg for leg in SCORE_LEGS if legs[leg] is None]
    total = None if missing else sum(int(legs[leg] or 0) for leg in SCORE_LEGS)
    return {
        "subcontractor_id": sub_id,
        "reference": subcontractor["reference"],
        "name": subcontractor["name"],
        "trade": subcontractor["trade"],
        "status": subcontractor["status"],
        "completed_orders": completed,
        "on_time_orders": on_time,
        "late_orders": late,
        "on_time_bp": (on_time * 10000) // completed if completed else None,
        "late_days_total": late_days,
        "avg_days_late_x100": (late_days * 100) // late if late else None,
        "defects_by_severity": defects_by_severity,
        "open_defects": open_defects,
        "matched_invoices": matched,
        "invoiced_cents": int(invoices.get("invoiced") or 0),
        "agreed_cents": agreed,
        "net_variance_cents": int(invoices.get("net_variance") or 0),
        "abs_variance_cents": abs_variance,
        "variance_bp": (abs_variance * 10000) // agreed if agreed else None,
        "score_legs": legs,
        "score": total,
        "score_missing": missing,
        "score_basis": "on-time 400 + defects 300 + invoice accuracy 300",
    }


def subcontractor_scorecard(db: Database, subcontractor_id: int) -> Row:
    with db.read() as conn:
        subcontractor = require_row(
            conn,
            "SELECT * FROM subcontractors WHERE id = ?",
            (subcontractor_id,),
            f"subcontractor {subcontractor_id} does not exist",
            code="subcontractor_not_found",
        )
        return _scorecard(conn, subcontractor)


def preferred_suppliers(db: Database, *, trade: str | None = None) -> Row:
    """Active firms ranked by score; unscored firms listed apart."""
    with db.read() as conn:
        if trade is None:
            firms = fetch_all(
                conn, "SELECT * FROM subcontractors WHERE status = 'active' ORDER BY name, id"
            )
        else:
            firms = fetch_all(
                conn,
                "SELECT * FROM subcontractors WHERE status = 'active' AND trade = ?"
                " ORDER BY name, id",
                (trade,),
            )
        cards = [_scorecard(conn, firm) for firm in firms]
    scored = sorted(
        (card for card in cards if card["score"] is not None),
        key=lambda card: (-int(card["score"]), -int(card["completed_orders"]), str(card["name"])),
    )
    for rank, card in enumerate(scored, start=1):
        card["rank"] = rank
    unscored = [card for card in cards if card["score"] is None]
    return {
        "trade": trade,
        "ranked": scored,
        "unscored": unscored,
        "as_of": date.today().isoformat(),
    }
