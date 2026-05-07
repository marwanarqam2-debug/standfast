"""Extension request reports: ageing, summary, pending value.

Counts and exact-cent totals are set-based; rates are basis
points with the denominator stated beside them and ``null`` when
there is nothing to divide by -- an approval rate over no decided
requests would be invented, so it is not stated.
"""

from __future__ import annotations

from datetime import date

from standfast.extensions import REQUEST_STATUSES, list_extension_requests
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all, status_counts


def extension_ageing(db: Database, *, as_of: date) -> list[Row]:
    """Pending requests oldest first, expired ones named as such."""
    rows = [row for row in list_extension_requests(db, as_of=as_of, status="pending")]
    return sorted(rows, key=lambda row: (str(row["requested_on"]), int(row["id"])))


def extension_summary(db: Database, *, as_of: date) -> Row:
    """Counts by status, decided approval rate, applied value."""
    with db.read() as conn:
        counts = status_counts(conn, "hire_extension_requests", REQUEST_STATUSES)
        totals = fetch_all(
            conn,
            "SELECT status, COALESCE(SUM(extension_charge_cents), 0) AS cents,"
            " COALESCE(SUM(extra_weeks), 0) AS weeks"
            " FROM hire_extension_requests GROUP BY status",
        )
        expired = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM hire_extension_requests"
            " WHERE status = 'pending' AND expires_on IS NOT NULL AND expires_on < ?",
            (as_of.isoformat(),),
        )[0]["n"]
    by_status = {str(row["status"]): row for row in totals}
    decided = counts["approved"] + counts["rejected"] + counts["applied"]
    approved = counts["approved"] + counts["applied"]
    return {
        "as_of": as_of.isoformat(),
        "counts": counts,
        "expired_pending": int(expired),
        "decided": decided,
        "approval_rate_bp": basis_points(approved, decided),
        "pending_charge_cents": int(by_status.get("pending", {}).get("cents", 0)),
        "applied_charge_cents": int(by_status.get("applied", {}).get("cents", 0)),
        "applied_extra_weeks": int(by_status.get("applied", {}).get("weeks", 0)),
    }
