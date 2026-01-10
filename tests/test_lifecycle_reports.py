"""Lifecycle reports: age, remaining life, replacement forecast."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component
from standfast.errors import ValidationError
from standfast.lifecycle import record_lifecycle_event, set_expected_life
from standfast.lifecycle_reports import (
    add_years,
    age_profile,
    lifecycle_summary,
    remaining_life,
    replacement_forecast,
)
from standfast.settings import set_setting
from standfast.store import Database

NOW = "2026-01-01T00:00:00+00:00"
AS_OF = date(2026, 1, 1)


def _line(
    db: Database,
    actor: str,
    sku: str,
    *,
    acquired_on: date,
    quantity: int,
    life_years: int,
    replacement_cents: int = 1_000,
) -> None:
    create_component(
        db,
        actor=actor,
        sku=sku,
        name=sku,
        category="tube",
        stock_total=quantity,
        replacement_cost_cents=replacement_cents,
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku=sku,
        kind="acquired",
        quantity=quantity,
        occurred_on=acquired_on,
        unit_cost_cents=800,
    )
    if life_years:
        set_expected_life(db, actor=actor, sku=sku, years=life_years)


def test_add_years_leap_clamp() -> None:
    assert add_years(date(2020, 2, 29), 5) == date(2025, 2, 28)
    assert add_years(date(2020, 2, 29), 4) == date(2024, 2, 29)
    assert add_years(date(2020, 1, 15), 10) == date(2030, 1, 15)


def test_age_profile_statuses(db: Database, actor: str) -> None:
    _line(db, actor, "OLD-1", acquired_on=date(2010, 1, 1), quantity=10, life_years=10)
    _line(db, actor, "DUE-1", acquired_on=date(2016, 6, 1), quantity=10, life_years=10)
    _line(db, actor, "NEW-1", acquired_on=date(2025, 1, 1), quantity=10, life_years=10)
    _line(db, actor, "UNK-1", acquired_on=date(2020, 1, 1), quantity=10, life_years=0)
    create_component(db, actor=actor, sku="BARE-1", name="Bare", category="board")
    profile = age_profile(db, as_of=AS_OF)
    by_sku = {row["sku"]: row for row in profile["components"]}
    assert by_sku["OLD-1"]["life_status"] == "past_expected_life"
    assert by_sku["OLD-1"]["end_of_expected_life"] == "2020-01-01"
    assert by_sku["OLD-1"]["remaining_days"] == (date(2020, 1, 1) - AS_OF).days
    assert by_sku["DUE-1"]["life_status"] == "due_within_window"
    assert by_sku["NEW-1"]["life_status"] == "in_life"
    assert by_sku["UNK-1"]["life_status"] == "unrecorded"
    assert by_sku["UNK-1"]["age_days"] is None
    assert by_sku["BARE-1"]["life_status"] == "unrecorded"
    assert profile["status_counts"] == {
        "past_expected_life": 1,
        "due_within_window": 1,
        "in_life": 1,
        "unrecorded": 2,
    }
    # worst remaining first, unrecorded last
    assert profile["components"][0]["sku"] == "OLD-1"
    assert profile["components"][-1]["life_status"] == "unrecorded"


def test_age_profile_due_window_setting(db: Database, actor: str) -> None:
    _line(db, actor, "DUE-1", acquired_on=date(2016, 6, 1), quantity=10, life_years=10)
    set_setting(db, actor=actor, key="lifecycle.due_within_days", value=30)
    profile = age_profile(db, as_of=AS_OF)
    assert profile["due_within_days"] == 30
    assert profile["components"][0]["life_status"] == "in_life"


def test_fully_retired_status(db: Database, actor: str) -> None:
    _line(db, actor, "OLD-1", acquired_on=date(2010, 1, 1), quantity=10, life_years=10)
    record_lifecycle_event(
        db,
        actor=actor,
        sku="OLD-1",
        kind="retired",
        quantity=10,
        occurred_on=date(2020, 6, 1),
    )
    profile = age_profile(db, as_of=AS_OF)
    assert profile["components"][0]["life_status"] == "fully_retired"


def _hire(db: Database, *, quantity: int, start: str, end: str) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at)"
            " VALUES ('HIRE-1', 1, 'closed', ?, ?, 'sam', ?)",
            (start, end, NOW),
        )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (1, 1, ?, 500)",
            (quantity,),
        )


def test_remaining_life_wear_adjustment(db: Database, actor: str) -> None:
    # 10 units in service since 2025-01-01, life 2 years -> end
    # 2027-01-01, calendar remaining at 2026-01-01 is 365 days.
    _line(db, actor, "TUBE-1", acquired_on=date(2025, 1, 1), quantity=10, life_years=2)
    # 10 units out for 2025-01-01..2025-12-31 = 365 days: usage
    # 3650 unit-days; fleet unit-days 10 * 366 = 3660.
    _hire(db, quantity=10, start="2025-01-01", end="2025-12-31")
    report = remaining_life(db, as_of=AS_OF)
    row = report["components"][0]
    assert row["remaining_days"] == 365
    assert row["usage_unit_days"] == 3650
    assert row["fleet_unit_days"] == 3660
    # utilisation 3650/3660 = 9973bp; factor 0.5/utilisation bounded
    # below at 0.5 -> wear-adjusted 365 * 0.5 = 182.5 -> 183 half-up
    assert row["utilisation_basis_points"] == 9973
    assert row["wear_adjusted_remaining_days"] == 183
    assert "50% reference" in report["method"]


def test_remaining_life_no_usage_is_null(db: Database, actor: str) -> None:
    _line(db, actor, "TUBE-1", acquired_on=date(2025, 1, 1), quantity=10, life_years=2)
    row = remaining_life(db, as_of=AS_OF)["components"][0]
    assert row["usage_unit_days"] == 0
    assert row["utilisation_basis_points"] == 0
    assert row["wear_adjusted_remaining_days"] is None
    assert row["wear_adjusted_end"] is None


def test_remaining_life_past_life(db: Database, actor: str) -> None:
    _line(db, actor, "OLD-1", acquired_on=date(2010, 1, 1), quantity=10, life_years=10)
    row = remaining_life(db, as_of=AS_OF)["components"][0]
    assert row["remaining_days"] < 0
    assert row["wear_adjusted_remaining_days"] == row["remaining_days"]


def test_replacement_forecast(db: Database, actor: str) -> None:
    _line(
        db,
        actor,
        "OLD-1",
        acquired_on=date(2010, 1, 1),
        quantity=10,
        life_years=10,
        replacement_cents=1_000,
    )
    _line(
        db,
        actor,
        "DUE-1",
        acquired_on=date(2016, 6, 1),
        quantity=20,
        life_years=10,
        replacement_cents=500,
    )
    _line(
        db,
        actor,
        "LATER-1",
        acquired_on=date(2020, 1, 1),
        quantity=5,
        life_years=10,
        replacement_cents=2_000,
    )
    _line(db, actor, "UNK-1", acquired_on=date(2020, 1, 1), quantity=7, life_years=0)
    _line(db, actor, "FAR-1", acquired_on=date(2025, 1, 1), quantity=3, life_years=20)
    forecast = replacement_forecast(db, as_of=AS_OF, years=5)
    buckets = {bucket["year"]: bucket for bucket in forecast["buckets"]}
    # overdue OLD-1 lands in the first bucket: 10 * 1000
    assert buckets[2026]["overdue"] is True
    assert buckets[2026]["skus"] == ["OLD-1", "DUE-1"] or set(buckets[2026]["skus"]) == {
        "OLD-1",
        "DUE-1",
    }
    assert buckets[2026]["capital_cents"] == 10 * 1_000 + 20 * 500
    assert buckets[2030]["capital_cents"] == 5 * 2_000
    assert forecast["total_capital_cents"] == 30_000
    assert buckets[2030]["cumulative_capital_cents"] == 30_000
    assert forecast["unrecorded_lines"] == 1
    assert forecast["beyond_horizon_lines"] == 1
    with pytest.raises(ValidationError):
        replacement_forecast(db, as_of=AS_OF, years=0)
    with pytest.raises(ValidationError):
        replacement_forecast(db, as_of=AS_OF, years=26)


def test_lifecycle_summary(db: Database, actor: str) -> None:
    _line(
        db,
        actor,
        "OLD-1",
        acquired_on=date(2010, 1, 1),
        quantity=10,
        life_years=10,
        replacement_cents=1_000,
    )
    create_component(db, actor=actor, sku="BARE-1", name="Bare", category="board")
    record_lifecycle_event(
        db,
        actor=actor,
        sku="BARE-1",
        kind="acquired",
        quantity=4,
        occurred_on=date(2024, 1, 1),
    )
    summary = lifecycle_summary(db, as_of=AS_OF)
    assert summary["component_lines"] == 2
    assert summary["past_expected_life_lines"] == 1
    assert summary["unrecorded_lines"] == 1
    assert summary["capital_at_risk_cents"] == 10_000
    assert summary["event_count"] == 2
    assert summary["acquired_capital_cents"] == 10 * 800
    assert summary["acquired_unpriced_quantity"] == 4
