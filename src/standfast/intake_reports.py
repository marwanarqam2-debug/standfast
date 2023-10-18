"""Intake reports: what arrived, what was decided, what is waiting.

Rates state their denominators and are ``None`` -- never a
fabricated zero -- when nothing has been decided yet. Pending
ageing is the operationally important number: an undecided EDI
order is a customer who thinks they have booked kit.
"""

from __future__ import annotations

from datetime import date

from standfast.intake import ORDER_STATUSES
from standfast.store import Database, Row, fetch_all, fetch_one


def _bp(numerator: int, denominator: int) -> int | None:
    if denominator == 0:
        return None
    return (numerator * 10000 * 2 + denominator) // (2 * denominator)


def intake_summary(db: Database) -> Row:
    """Counts by status and source, with decision rates."""
    with db.read() as conn:
        by_status = {status: 0 for status in ORDER_STATUSES}
        for row in fetch_all(
            conn, "SELECT status, COUNT(*) AS n FROM intake_orders GROUP BY status"
        ):
            by_status[str(row["status"])] = int(row["n"])
        by_source = fetch_all(
            conn,
            "SELECT b.source_name,"
            " COUNT(DISTINCT b.id) AS batches,"
            " COUNT(o.id) AS orders,"
            " COALESCE(SUM(CASE WHEN o.status = 'accepted' THEN 1 ELSE 0 END), 0)"
            "   AS accepted,"
            " COALESCE(SUM(CASE WHEN o.status = 'rejected' THEN 1 ELSE 0 END), 0)"
            "   AS rejected,"
            " COALESCE(SUM(CASE WHEN o.status = 'invalid' THEN 1 ELSE 0 END), 0)"
            "   AS invalid,"
            " COALESCE(SUM(CASE WHEN o.status = 'duplicate' THEN 1 ELSE 0 END), 0)"
            "   AS duplicate,"
            " COALESCE(SUM(CASE WHEN o.status = 'pending' THEN 1 ELSE 0 END), 0)"
            "   AS pending"
            " FROM intake_batches b LEFT JOIN intake_orders o ON o.batch_id = b.id"
            " GROUP BY b.source_name ORDER BY b.source_name",
        )
        totals = fetch_one(
            conn,
            "SELECT COUNT(*) AS batches, COALESCE(SUM(order_count), 0) AS orders"
            " FROM intake_batches",
        )
    decided = by_status["accepted"] + by_status["rejected"]
    received = sum(by_status.values())
    return {
        "batches": int(totals["batches"]) if totals else 0,
        "orders": received,
        "by_status": by_status,
        "decided": decided,
        "acceptance_rate_bp": _bp(by_status["accepted"], decided),
        "invalid_rate_bp": _bp(by_status["invalid"], received),
        "duplicate_rate_bp": _bp(by_status["duplicate"], received),
        "by_source": by_source,
    }


def intake_ageing(db: Database, *, as_of: date) -> Row:
    """Pending orders bucketed by whole days waiting."""
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT COUNT(*) AS pending,"
            " COALESCE(SUM(CASE WHEN age <= 1 THEN 1 ELSE 0 END), 0) AS age_0_1,"
            " COALESCE(SUM(CASE WHEN age BETWEEN 2 AND 7 THEN 1 ELSE 0 END), 0)"
            "   AS age_2_7,"
            " COALESCE(SUM(CASE WHEN age BETWEEN 8 AND 30 THEN 1 ELSE 0 END), 0)"
            "   AS age_8_30,"
            " COALESCE(SUM(CASE WHEN age > 30 THEN 1 ELSE 0 END), 0) AS age_over_30,"
            " MAX(age) AS oldest_days"
            " FROM (SELECT CAST(julianday(?) - julianday(substr(created_at, 1, 10))"
            "        AS INTEGER) AS age FROM intake_orders WHERE status = 'pending')",
            (as_of.isoformat(),),
        )
        oldest = fetch_all(
            conn,
            "SELECT o.id, o.idempotency_key, o.kind, o.customer_name,"
            " c.name AS resolved_customer_name, o.start_date, o.created_at,"
            " CAST(julianday(?) - julianday(substr(o.created_at, 1, 10)) AS INTEGER)"
            "   AS age_days"
            " FROM intake_orders o LEFT JOIN customers c ON c.id = o.customer_id"
            " WHERE o.status = 'pending' ORDER BY o.created_at, o.id LIMIT 20",
            (as_of.isoformat(),),
        )
    assert row is not None
    return {
        "as_of": as_of.isoformat(),
        "pending": int(row["pending"]),
        "buckets": {
            "0_1_days": int(row["age_0_1"]),
            "2_7_days": int(row["age_2_7"]),
            "8_30_days": int(row["age_8_30"]),
            "over_30_days": int(row["age_over_30"]),
        },
        "oldest_days": row["oldest_days"],
        "oldest": oldest,
    }
