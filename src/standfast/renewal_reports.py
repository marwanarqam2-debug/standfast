"""Renewal reports: what is expiring, what was offered, what lapsed."""

from __future__ import annotations

from datetime import date

from standfast.money import basis_points
from standfast.renewals import expiring_without_case, get_renewal_case, list_renewal_cases
from standfast.store import Database, Row, status_counts


def renewal_ageing(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open cases oldest due first, with quote counts."""
    effective = as_of or date.today()
    cases = list_renewal_cases(db, status="open", as_of=effective)
    with db.read() as conn:
        counts = {
            int(row["case_id"]): int(row["n"])
            for row in conn.execute(
                "SELECT case_id, COUNT(*) AS n FROM insurance_renewal_quotes GROUP BY case_id"
            )
        }
    for case in cases:
        case["quote_count"] = counts.get(int(case["id"]), 0)
    return cases


def renewal_summary(db: Database, *, as_of: date | None = None) -> Row:
    """Case counts by status, lapse warnings and premium movement.

    Premium movement compares accepted quotes with the expiring
    policies they replaced, in exact cents and basis points; it
    is ``None`` when nothing has been accepted yet, never a
    fabricated zero.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        counts = status_counts(
            conn,
            "insurance_renewal_cases",
            ("open", "accepted", "declined", "lapsed", "cancelled"),
        )
        movement = conn.execute(
            "SELECT COUNT(*) AS accepted,"
            " COALESCE(SUM(q.premium_cents), 0) AS new_premium_cents,"
            " COALESCE(SUM(p.premium_cents), 0) AS old_premium_cents"
            " FROM insurance_renewal_cases c"
            " JOIN insurance_renewal_quotes q ON q.id = c.accepted_quote_id"
            " JOIN insurance_policies p ON p.id = c.policy_id"
            " WHERE c.status = 'accepted'"
        ).fetchone()
    accepted = int(movement["accepted"])
    new_premium = int(movement["new_premium_cents"])
    old_premium = int(movement["old_premium_cents"])
    return {
        "as_of": effective.isoformat(),
        "cases": counts,
        "expiring_without_case": len(expiring_without_case(db, as_of=effective)),
        "accepted": accepted,
        "premium_movement_cents": new_premium - old_premium if accepted else None,
        "premium_movement_bp": (
            basis_points(new_premium - old_premium, old_premium)
            if accepted and old_premium
            else None
        ),
    }


def renewal_quote_comparison(db: Database, case_id: int, *, as_of: date | None = None) -> Row:
    """Quotes side by side against the expiring policy, exact cents."""
    case = get_renewal_case(db, case_id, as_of=as_of)
    quotes = []
    for quote in case["quotes"]:
        quotes.append(
            {
                **quote,
                "premium_delta_cents": int(quote["premium_cents"])
                - int(case["policy_premium_cents"]),
                "cover_delta_cents": int(quote["cover_limit_cents"])
                - int(case["policy_cover_limit_cents"]),
                "excess_delta_cents": int(quote["excess_cents"]) - int(case["policy_excess_cents"]),
                "gap_days": (
                    date.fromisoformat(str(quote["valid_from"]))
                    - date.fromisoformat(str(case["policy_valid_to"]))
                ).days
                - 1,
            }
        )
    return {"case": {k: v for k, v in case.items() if k != "quotes"}, "quotes": quotes}
