"""Insurance reports: expiry, cover adequacy, claims ratio.

Cover adequacy compares the replacement value of kit on a hire
(or the hire behind a job) with the plant policy in force on the
relevant date. No policy in force is reported as exactly that --
``covered`` false with a reason -- never as a silent pass.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import NotFoundError, ValidationError
from standfast.insurance import POLICY_KINDS, list_policies, policy_state
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_choice, require_non_negative_int


def policy_expiry_report(db: Database, *, as_of: date, within_days: int = 30) -> list[Row]:
    """Active/pending policies expiring within the window, plus expired."""
    require_non_negative_int(within_days, field="within days")
    rows = []
    for policy in list_policies(db, as_of=as_of):
        if policy["state"] == "cancelled":
            continue
        if int(policy["days_remaining"]) <= within_days:
            rows.append(policy)
    return rows


def expired_policies(db: Database, *, as_of: date) -> list[Row]:
    """Policies whose cover has lapsed with no renewal in force.

    A kind counts as lapsed only when no other policy of that kind
    is active on the date -- a renewed policy silences the old one.
    """
    policies = list_policies(db, as_of=as_of)
    active_kinds = {str(p["kind"]) for p in policies if p["state"] == "active"}
    return [
        policy
        for policy in policies
        if policy["state"] == "expired" and str(policy["kind"]) not in active_kinds
    ]


def cover_check(db: Database, *, kind: str, value_cents: int, as_of: date) -> Row:
    """Is ``value_cents`` covered by a policy of ``kind`` on ``as_of``?"""
    clean_kind = require_choice(kind, POLICY_KINDS, field="policy kind")
    require_non_negative_int(value_cents, field="value cents")
    candidates = [
        policy
        for policy in list_policies(db, kind=clean_kind, as_of=as_of)
        if policy["state"] == "active"
    ]
    if not candidates:
        return {
            "kind": clean_kind,
            "as_of": as_of.isoformat(),
            "value_cents": value_cents,
            "covered": False,
            "reason": f"no {clean_kind} policy in force on {as_of.isoformat()}",
            "policy_reference": None,
            "cover_limit_cents": None,
            "shortfall_cents": value_cents,
        }
    best = max(candidates, key=lambda policy: int(policy["cover_limit_cents"]))
    limit = int(best["cover_limit_cents"])
    shortfall = max(0, value_cents - limit)
    return {
        "kind": clean_kind,
        "as_of": as_of.isoformat(),
        "value_cents": value_cents,
        "covered": shortfall == 0,
        "reason": (
            "within cover limit"
            if shortfall == 0
            else f"value exceeds the {best['reference']} limit by {shortfall} cents"
        ),
        "policy_reference": best["reference"],
        "cover_limit_cents": limit,
        "excess_cents": int(best["excess_cents"]),
        "shortfall_cents": shortfall,
    }


def _hire_kit_value(db: Database, hire_id: int) -> tuple[Row, int]:
    with db.read() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        row = fetch_one(
            conn,
            "SELECT COALESCE(SUM((hl.quantity - hl.returned_quantity"
            " - hl.damaged_quantity - hl.lost_quantity)"
            " * c.replacement_cost_cents), 0) AS value_cents"
            " FROM hire_lines hl JOIN components c ON c.id = hl.component_id"
            " WHERE hl.hire_id = ?",
            (hire_id,),
        )
    return hire, int(row["value_cents"]) if row else 0


def hire_cover_check(db: Database, *, hire_id: int, as_of: date) -> Row:
    """Plant cover against the replacement value still out on a hire."""
    hire, value = _hire_kit_value(db, hire_id)
    result = cover_check(db, kind="plant", value_cents=value, as_of=as_of)
    result["hire_id"] = hire_id
    result["hire_reference"] = hire["reference"]
    result["hire_status"] = hire["status"]
    return result


def job_cover_check(db: Database, *, job_id: int, as_of: date) -> Row:
    """Plant cover for the hire behind a job; jobs without a hire
    have no kit value and say so."""
    with db.read() as conn:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    if job is None:
        raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
    if job["hire_id"] is None:
        return {
            "job_id": job_id,
            "job_reference": job["reference"],
            "hire_id": None,
            "covered": None,
            "reason": "job has no hire; no kit value to cover",
            "value_cents": 0,
        }
    result = hire_cover_check(db, hire_id=int(job["hire_id"]), as_of=as_of)
    result["job_id"] = job_id
    result["job_reference"] = job["reference"]
    return result


def claims_ratio_report(db: Database, *, year: int) -> list[Row]:
    """Settled claims as basis points of premium, per policy kind.

    Premium counts policies whose period overlaps the year; settled
    counts claims settled in the year. Ratio is null when premium
    is zero -- a ratio against nothing is not zero, it is unknown.
    """
    if not 2000 <= year <= 2100:
        raise ValidationError("year must be between 2000 and 2100", code="year_invalid")
    start, end = f"{year}-01-01", f"{year}-12-31"
    with db.read() as conn:
        premiums = fetch_all(
            conn,
            "SELECT kind, COUNT(*) AS policies, SUM(premium_cents) AS premium_cents"
            " FROM insurance_policies WHERE status = 'active'"
            " AND valid_from <= ? AND valid_to >= ? GROUP BY kind",
            (end, start),
        )
        claims = fetch_all(
            conn,
            "SELECT p.kind, COUNT(*) AS claims,"
            " SUM(c.amount_claimed_cents) AS claimed_cents,"
            " SUM(COALESCE(c.amount_settled_cents, 0)) AS settled_cents,"
            " SUM(c.excess_applied_cents) AS excess_cents"
            " FROM insurance_claims c"
            " JOIN insurance_policies p ON p.id = c.policy_id"
            " WHERE c.settled_on BETWEEN ? AND ? GROUP BY p.kind",
            (start, end),
        )
        open_claims = fetch_all(
            conn,
            "SELECT p.kind, COUNT(*) AS open_claims,"
            " SUM(c.amount_claimed_cents) AS open_claimed_cents"
            " FROM insurance_claims c"
            " JOIN insurance_policies p ON p.id = c.policy_id"
            " WHERE c.status IN ('notified', 'assessed') GROUP BY p.kind",
        )
    by_kind: dict[str, Row] = {}
    for row in premiums:
        by_kind[str(row["kind"])] = {
            "kind": row["kind"],
            "year": year,
            "policies": int(row["policies"]),
            "premium_cents": int(row["premium_cents"]),
            "settled_claims": 0,
            "claimed_cents": 0,
            "settled_cents": 0,
            "excess_cents": 0,
            "open_claims": 0,
            "open_claimed_cents": 0,
        }
    for row in claims:
        entry = by_kind.setdefault(
            str(row["kind"]),
            {
                "kind": row["kind"],
                "year": year,
                "policies": 0,
                "premium_cents": 0,
                "settled_claims": 0,
                "claimed_cents": 0,
                "settled_cents": 0,
                "excess_cents": 0,
                "open_claims": 0,
                "open_claimed_cents": 0,
            },
        )
        entry["settled_claims"] = int(row["claims"])
        entry["claimed_cents"] = int(row["claimed_cents"])
        entry["settled_cents"] = int(row["settled_cents"])
        entry["excess_cents"] = int(row["excess_cents"])
    for row in open_claims:
        existing = by_kind.get(str(row["kind"]))
        if existing is not None:
            existing["open_claims"] = int(row["open_claims"])
            existing["open_claimed_cents"] = int(row["open_claimed_cents"])
    for entry in by_kind.values():
        premium = int(entry["premium_cents"])
        entry["claims_ratio_basis_points"] = (
            int(entry["settled_cents"]) * 10_000 // premium if premium > 0 else None
        )
    return [by_kind[kind] for kind in sorted(by_kind)]


def policy_cover_on(db: Database, *, kind: str, on_date: date) -> Row | None:
    """The best policy of a kind in force on a date, or None."""
    candidates = [
        policy
        for policy in list_policies(db, kind=kind, as_of=on_date)
        if policy_state(policy, on_date) == "active"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda policy: int(policy["cover_limit_cents"]))
