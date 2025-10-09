"""Investigation reporting: position, root causes, ageing.

Rates carry their denominators and are ``None`` at zero -- a
sign-off rate over no concluded investigations is not 0%, it is
unknown. Root-cause shares are basis points of concluded or
signed-off investigations, the only ones with a category.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.investigation_actions import (
    RECOMMENDATION_STATUSES,
    list_recommendations,
)
from standfast.investigations import (
    INVESTIGATION_STATUSES,
    LIVE_STATUSES,
    ROOT_CAUSE_CATEGORIES,
    list_investigations,
)
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, fetch_required


def _bp(numerator: int, denominator: int) -> int | None:
    if denominator == 0:
        return None
    return round_half_up(Fraction(numerator * 10000, denominator))


def investigation_summary(db: Database, *, as_of: date) -> Row:
    with db.read() as conn:
        by_status = {status: 0 for status in INVESTIGATION_STATUSES}
        for row in fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n FROM incident_investigations GROUP BY status",
        ):
            by_status[str(row["status"])] = int(row["n"])
        overdue = fetch_required(
            conn,
            "SELECT COUNT(*) AS n FROM incident_investigations"
            " WHERE status IN ('open', 'concluded') AND due_on < ?",
            (as_of.isoformat(),),
        )
        recommendations = {status: 0 for status in RECOMMENDATION_STATUSES}
        for row in fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n FROM investigation_recommendations GROUP BY status",
        ):
            recommendations[str(row["status"])] = int(row["n"])
        evidence = fetch_required(conn, "SELECT COUNT(*) AS n FROM investigation_evidence")
        incidents_without = fetch_required(
            conn,
            "SELECT COUNT(*) AS n FROM incidents i WHERE i.status != 'closed'"
            " AND i.severity IN ('major', 'fatal')"
            " AND NOT EXISTS (SELECT 1 FROM incident_investigations v"
            "  WHERE v.incident_id = i.id AND v.status != 'cancelled')",
        )
    concluded_or_signed = by_status["concluded"] + by_status["signed_off"]
    return {
        "as_of": as_of.isoformat(),
        "by_status": by_status,
        "live": sum(by_status[status] for status in LIVE_STATUSES),
        "overdue": int(overdue["n"]),
        "evidence_items": int(evidence["n"]),
        "recommendations_by_status": recommendations,
        "signoff_rate_bp": _bp(by_status["signed_off"], concluded_or_signed),
        "signoff_denominator": concluded_or_signed,
        "major_incidents_without_investigation": int(incidents_without["n"]),
    }


def root_cause_report(db: Database) -> Row:
    """Category counts and shares over concluded/signed-off only."""
    with db.read() as conn:
        counts = {category: 0 for category in ROOT_CAUSE_CATEGORIES}
        for row in fetch_all(
            conn,
            "SELECT root_cause_category AS category, COUNT(*) AS n"
            " FROM incident_investigations"
            " WHERE status IN ('concluded', 'signed_off')"
            " GROUP BY root_cause_category",
        ):
            counts[str(row["category"])] = int(row["n"])
    total = sum(counts.values())
    return {
        "total": total,
        "categories": [
            {
                "category": category,
                "count": counts[category],
                "share_bp": _bp(counts[category], total),
            }
            for category in ROOT_CAUSE_CATEGORIES
        ],
    }


def investigation_ageing(db: Database, *, as_of: date) -> Row:
    """Live investigations and undecided recommendations, oldest first."""
    live = [row for row in list_investigations(db, as_of=as_of) if row["status"] in LIVE_STATUSES]
    for row in live:
        opened = date.fromisoformat(str(row["opened_on"]))
        row["age_days"] = (as_of - opened).days
    live.sort(key=lambda row: (-int(row["age_days"]), int(row["id"])))
    undecided = [row for row in list_recommendations(db, status="open", as_of=as_of)]
    return {
        "as_of": as_of.isoformat(),
        "live_investigations": live,
        "live_count": len(live),
        "overdue_count": sum(1 for row in live if row["overdue"]),
        "undecided_recommendations": undecided,
        "undecided_count": len(undecided),
        "overdue_recommendation_count": sum(1 for row in undecided if row["overdue"]),
    }
