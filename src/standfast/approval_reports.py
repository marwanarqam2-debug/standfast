"""Approval reports: position, queues and ageing.

Rates state their denominators and are ``null`` when the
denominator is zero -- an approval rate over no decided chains
is not 0%, it is undefined. Ageing buckets pending chains by
days to expiry so expiring approvals surface before they lapse.
"""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all, fetch_one


def _bp(numerator: int, denominator: int) -> int | None:
    if denominator == 0:
        return None
    return (numerator * 10_000 + denominator // 2) // denominator


def approval_summary(db: Database, *, as_of: date | None = None) -> Row:
    when = as_of or date.today()
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(status = 'pending'), 0) AS pending,"
            " COALESCE(SUM(status = 'approved'), 0) AS approved,"
            " COALESCE(SUM(status = 'rejected'), 0) AS rejected,"
            " COALESCE(SUM(status = 'cancelled'), 0) AS cancelled,"
            " COALESCE(SUM(status = 'expired'), 0) AS expired,"
            " COALESCE(SUM(status = 'pending' AND expires_on < ?), 0)"
            "   AS pending_past_expiry,"
            " COALESCE(SUM(status = 'approved' AND applied_on IS NULL), 0)"
            "   AS approved_unapplied,"
            " COALESCE(SUM(status = 'approved' AND applied_on IS NOT NULL), 0)"
            "   AS applied"
            " FROM approval_chains",
            (when.isoformat(),),
        )
        by_kind = fetch_all(
            conn,
            "SELECT subject_kind, COUNT(*) AS chains,"
            " COALESCE(SUM(status = 'pending'), 0) AS pending,"
            " COALESCE(SUM(status = 'approved'), 0) AS approved"
            " FROM approval_chains GROUP BY subject_kind ORDER BY subject_kind",
        )
        delegations = fetch_one(
            conn,
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(revoked_on IS NULL AND starts_on <= ? AND ends_on >= ?), 0)"
            "   AS active"
            " FROM approval_delegations",
            (when.isoformat(), when.isoformat()),
        )
    assert row is not None and delegations is not None
    decided = int(row["approved"]) + int(row["rejected"])
    return {
        "as_of": when.isoformat(),
        **row,
        "decided": decided,
        "approval_rate_bp": _bp(int(row["approved"]), decided),
        "approval_rate_denominator": "approved + rejected chains",
        "by_subject_kind": by_kind,
        "delegations_total": int(delegations["total"]),
        "delegations_active": int(delegations["active"]),
    }


def pending_by_approver(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Current-step queue grouped by who must act next."""
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT COALESCE(s.named_approver, 'role:' || s.required_role) AS approver,"
            " COUNT(*) AS pending_chains,"
            " COALESCE(SUM(c.expires_on < ?), 0) AS past_expiry,"
            " MIN(c.expires_on) AS earliest_expiry"
            " FROM approval_chains c"
            " JOIN approval_steps s ON s.chain_id = c.id AND s.status = 'pending'"
            " WHERE c.status = 'pending'"
            " AND s.step_number = (SELECT MIN(s2.step_number) FROM approval_steps s2"
            "   WHERE s2.chain_id = c.id AND s2.status = 'pending')"
            " GROUP BY approver ORDER BY pending_chains DESC, approver",
            (when.isoformat(),),
        )
    return rows


def approval_ageing(db: Database, *, as_of: date | None = None) -> Row:
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT reference, subject_kind, subject_reference, requested_by,"
            " requested_on, expires_on FROM approval_chains"
            " WHERE status = 'pending' ORDER BY expires_on, id",
        )
    buckets = {"past_expiry": 0, "due_0_2_days": 0, "due_3_7_days": 0, "due_over_7_days": 0}
    for row in rows:
        days = (date.fromisoformat(str(row["expires_on"])) - when).days
        row["days_to_expiry"] = days
        if days < 0:
            buckets["past_expiry"] += 1
        elif days <= 2:
            buckets["due_0_2_days"] += 1
        elif days <= 7:
            buckets["due_3_7_days"] += 1
        else:
            buckets["due_over_7_days"] += 1
    return {"as_of": when.isoformat(), "pending": len(rows), "buckets": buckets, "chains": rows}
