"""Lifecycle reports: age profile, remaining life, replacement capital.

Age is measured from the first acquired/commissioned event -- the
day the line entered service on the record. End of expected life
is that date plus ``expected_life_years`` calendar years (29
February clamps to 28 February). Lines with no events or no
recorded life are reported as unrecorded, never aged by guesswork.

Remaining life has two stated views. Calendar remaining is exact:
end of expected life less ``as_of``. Wear-adjusted remaining
scales the calendar remainder by usage intensity: unit-days on
hire over unit-days in service, against a 50% reference
utilisation, bounded to [0.5x, 2x] so a quiet or frantic line
cannot produce absurd dates. It is a planning estimate, labelled
as such in every result, computed with exact fractions and
rounded half-up once. No usage history means no wear estimate
(``null``), not a fabricated one.

Replacement forecast buckets the in-service quantity of lines
reaching end of expected life by calendar year, valued at today's
replacement cost in exact cents. Past-life lines land in the
first bucket as overdue; unrecorded lines are counted separately
and never forecast.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ValidationError
from standfast.lifecycle import fleet_quantities
from standfast.money import round_half_up
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_required

REMAINING_LIFE_METHOD = (
    "calendar remaining is end of expected life less as_of; "
    "wear-adjusted remaining scales it by 50% reference utilisation "
    "over actual unit-day utilisation, bounded to [0.5x, 2x], exact "
    "fractions rounded half-up once; null without usage history"
)
_REFERENCE_UTILISATION = Fraction(1, 2)


def add_years(day: date, years: int) -> date:
    """Calendar anniversary; 29 February clamps to 28 February."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def _component_rows(conn: sqlite3.Connection) -> list[Row]:
    return fetch_all(conn, "SELECT * FROM components ORDER BY sku")


def _profile(conn: sqlite3.Connection, component: Row, *, as_of: date, due_days: int) -> Row:
    fleet = fleet_quantities(conn, int(component["id"]))
    life_years = int(component["expected_life_years"])
    since = fleet["in_service_since"]
    base: Row = {
        "component_id": int(component["id"]),
        "sku": component["sku"],
        "name": component["name"],
        "category": component["category"],
        "component_status": component["status"],
        "expected_life_years": life_years,
        "in_service_since": since,
        "in_service_quantity": fleet["in_service_quantity"],
        "retired_quantity": fleet["retired_quantity"],
        "stock_total": int(component["stock_total"]),
        "replacement_cost_cents": int(component["replacement_cost_cents"]),
    }
    if since is None or life_years == 0:
        return {
            **base,
            "age_days": None,
            "end_of_expected_life": None,
            "remaining_days": None,
            "life_status": "unrecorded",
        }
    start = date.fromisoformat(str(since))
    end = add_years(start, life_years)
    remaining = (end - as_of).days
    if int(fleet["in_service_quantity"]) == 0 and int(fleet["effective_fleet_quantity"]) > 0:
        status = "fully_retired"
    elif remaining < 0:
        status = "past_expected_life"
    elif remaining <= due_days:
        status = "due_within_window"
    else:
        status = "in_life"
    return {
        **base,
        "age_days": (as_of - start).days,
        "end_of_expected_life": end.isoformat(),
        "remaining_days": remaining,
        "life_status": status,
    }


def age_profile(db: Database, *, as_of: date) -> Row:
    """Every component line aged against its expected life."""
    due_days = int(setting_value(db, "lifecycle.due_within_days"))
    with db.read() as conn:
        rows = [
            _profile(conn, component, as_of=as_of, due_days=due_days)
            for component in _component_rows(conn)
        ]
    counts: dict[str, int] = {}
    for row in rows:
        counts[str(row["life_status"])] = counts.get(str(row["life_status"]), 0) + 1
    rows.sort(
        key=lambda row: (
            row["remaining_days"] is None,
            int(row["remaining_days"]) if row["remaining_days"] is not None else 0,
            str(row["sku"]),
        )
    )
    return {
        "as_of": as_of.isoformat(),
        "due_within_days": due_days,
        "components": rows,
        "component_count": len(rows),
        "status_counts": counts,
    }


def _usage_unit_days(conn: sqlite3.Connection, component_id: int, *, as_of: date) -> int:
    """Quantity-days on hires that promised stock, capped at as_of."""
    rows = fetch_all(
        conn,
        "SELECT hl.quantity, h.start_date,"
        " COALESCE(h.actual_end_date, h.expected_end_date) AS end_date"
        " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        " WHERE hl.component_id = ?"
        " AND h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')",
        (component_id,),
    )
    total = 0
    for row in rows:
        start = date.fromisoformat(str(row["start_date"]))
        end = min(date.fromisoformat(str(row["end_date"])), as_of)
        days = (end - start).days + 1
        if days > 0:
            total += int(row["quantity"]) * days
    return total


def remaining_life(db: Database, *, as_of: date) -> Row:
    """Calendar and wear-adjusted remaining life per recorded line."""
    due_days = int(setting_value(db, "lifecycle.due_within_days"))
    rows: list[Row] = []
    with db.read() as conn:
        for component in _component_rows(conn):
            profile = _profile(conn, component, as_of=as_of, due_days=due_days)
            if profile["life_status"] == "unrecorded":
                continue
            start = date.fromisoformat(str(profile["in_service_since"]))
            in_service_days = max((as_of - start).days + 1, 1)
            fleet_days = int(profile["in_service_quantity"]) * in_service_days
            usage = _usage_unit_days(conn, int(component["id"]), as_of=as_of)
            utilisation = Fraction(usage, fleet_days) if fleet_days > 0 else None
            remaining = int(profile["remaining_days"])
            wear_adjusted: int | None = None
            if utilisation is not None and utilisation > 0 and remaining > 0:
                factor = _REFERENCE_UTILISATION / utilisation
                factor = max(Fraction(1, 2), min(Fraction(2), factor))
                wear_adjusted = round_half_up(Fraction(remaining) * factor)
            elif remaining <= 0:
                wear_adjusted = remaining
            rows.append(
                {
                    **profile,
                    "usage_unit_days": usage,
                    "fleet_unit_days": fleet_days,
                    "utilisation_basis_points": (
                        round_half_up(utilisation * 10_000) if utilisation is not None else None
                    ),
                    "wear_adjusted_remaining_days": wear_adjusted,
                    "wear_adjusted_end": (
                        (as_of + timedelta(days=wear_adjusted)).isoformat()
                        if wear_adjusted is not None
                        else None
                    ),
                }
            )
    rows.sort(key=lambda row: (int(row["remaining_days"]), str(row["sku"])))
    return {
        "as_of": as_of.isoformat(),
        "method": REMAINING_LIFE_METHOD,
        "components": rows,
        "component_count": len(rows),
    }


def replacement_forecast(db: Database, *, as_of: date, years: int = 5) -> Row:
    """Replacement capital by year for lines reaching end of life."""
    if not 1 <= years <= 25:
        raise ValidationError("forecast years must be between 1 and 25", code="years_invalid")
    due_days = int(setting_value(db, "lifecycle.due_within_days"))
    buckets: list[Row] = [
        {
            "year": as_of.year + offset,
            "overdue": offset == 0,
            "component_lines": 0,
            "quantity": 0,
            "capital_cents": 0,
            "skus": [],
        }
        for offset in range(years)
    ]
    unrecorded = 0
    beyond = 0
    with db.read() as conn:
        for component in _component_rows(conn):
            profile = _profile(conn, component, as_of=as_of, due_days=due_days)
            if profile["life_status"] == "unrecorded":
                unrecorded += 1
                continue
            if profile["life_status"] == "fully_retired":
                continue
            end = date.fromisoformat(str(profile["end_of_expected_life"]))
            offset = max(end.year - as_of.year, 0)
            if offset >= years:
                beyond += 1
                continue
            bucket = buckets[offset]
            quantity = int(profile["in_service_quantity"])
            bucket["component_lines"] += 1
            bucket["quantity"] += quantity
            bucket["capital_cents"] += quantity * int(profile["replacement_cost_cents"])
            bucket["skus"].append(profile["sku"])
    cumulative = 0
    for bucket in buckets:
        cumulative += int(bucket["capital_cents"])
        bucket["cumulative_capital_cents"] = cumulative
    return {
        "as_of": as_of.isoformat(),
        "years": years,
        "buckets": buckets,
        "total_capital_cents": cumulative,
        "unrecorded_lines": unrecorded,
        "beyond_horizon_lines": beyond,
        "valuation": "in-service quantity at today's replacement cost, exact cents",
    }


def lifecycle_summary(db: Database, *, as_of: date) -> Row:
    """Headline lifecycle counts and capital at risk."""
    profile = age_profile(db, as_of=as_of)
    counts = profile["status_counts"]
    capital_at_risk = sum(
        int(row["in_service_quantity"]) * int(row["replacement_cost_cents"])
        for row in profile["components"]
        if row["life_status"] in ("past_expected_life", "due_within_window")
    )
    with db.read() as conn:
        events = fetch_required(
            conn,
            "SELECT COUNT(*) AS event_count,"
            " COALESCE(SUM(CASE WHEN kind = 'acquired'"
            "   THEN quantity * COALESCE(unit_cost_cents, 0) END), 0)"
            "   AS acquired_capital_cents,"
            " COALESCE(SUM(CASE WHEN kind = 'acquired' AND unit_cost_cents IS NULL"
            "   THEN quantity END), 0) AS acquired_unpriced_quantity"
            " FROM component_lifecycle_events",
        )
    return {
        "as_of": as_of.isoformat(),
        "component_lines": profile["component_count"],
        "unrecorded_lines": counts.get("unrecorded", 0),
        "in_life_lines": counts.get("in_life", 0),
        "due_within_window_lines": counts.get("due_within_window", 0),
        "past_expected_life_lines": counts.get("past_expected_life", 0),
        "fully_retired_lines": counts.get("fully_retired", 0),
        "capital_at_risk_cents": capital_at_risk,
        "event_count": int(events["event_count"]),
        "acquired_capital_cents": int(events["acquired_capital_cents"]),
        "acquired_unpriced_quantity": int(events["acquired_unpriced_quantity"]),
    }
