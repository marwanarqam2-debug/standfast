"""Yard capacity plans: projection, overflow, rebalancing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.capacity import (
    apply_rebalance,
    archive_plan,
    compare_plans,
    create_plan,
    get_plan,
    list_plans,
    overflow_report,
    projected_units,
    rebalance_suggestions,
    utilisation_bp,
)
from standfast.catalogue import create_component
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard

DAY = date(2026, 12, 20)


def test_projection_arithmetic_exact() -> None:
    assert projected_units(100, 1000) == 110
    assert projected_units(101, 1000) == 112  # ceil(111.1)
    assert projected_units(100, -5000) == 50
    assert projected_units(0, 100000) == 0
    assert utilisation_bp(110, 100) == 11000
    assert utilisation_bp(1, 3) == 3333  # floor, stated
    assert utilisation_bp(50, 0) is None  # uncapped, never fake


@pytest.fixture
def yards(db: Database, actor: str) -> dict:
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=200)
    north = create_yard(db, actor=actor, name="North")
    south = create_yard(db, actor=actor, name="South")
    north_bay = create_location(
        db, actor=actor, yard_id=int(north["id"]), code="A1", capacity_units=100
    )
    south_bay = create_location(
        db, actor=actor, yard_id=int(south["id"]), code="B1", capacity_units=100
    )
    uncapped = create_location(db, actor=actor, yard_id=int(south["id"]), code="B2")
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(north_bay["id"]), quantity=90)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(south_bay["id"]), quantity=10)
    return {"north": north, "south": south, "north_bay": north_bay, "uncapped": uncapped}


def test_plan_overflow_and_report(db: Database, actor: str, yards: dict) -> None:
    plan = create_plan(db, actor=actor, name="Winter", as_of=DAY, horizon_weeks=12, growth_bp=2000)
    assert plan["reference"] == "CAP-000001"
    # north: 90 -> 108 projected, overflow 8; south bay 10 -> 12
    assert plan["total_overflow_units"] == 8
    assert plan["uncapped_locations"] == 1
    north_line = next(
        line for line in plan["lines"] if line["location_id"] == yards["north_bay"]["id"]
    )
    assert north_line["projected_units"] == 108
    assert north_line["utilisation_bp"] == 10800
    report = overflow_report(db, int(plan["id"]))
    assert report["yards"][0]["yard_name"] == "North"
    assert report["yards"][0]["overflow_units"] == 8
    assert len(report["overflow_lines"]) == 1
    assert list_plans(db, status="draft")[0]["total_overflow_units"] == 8


def test_rebalance_suggestions_and_apply_once(db: Database, actor: str, yards: dict) -> None:
    plan = create_plan(db, actor=actor, name="Winter", as_of=DAY, growth_bp=2000)
    suggestions = rebalance_suggestions(db, int(plan["id"]))
    assert len(suggestions) == 1
    assert suggestions[0]["quantity"] == 8
    assert suggestions[0]["sku"] == "TUBE-1"
    assert suggestions[0]["to_yard_name"] == "South"
    applied = apply_rebalance(db, actor=actor, plan_id=int(plan["id"]))
    assert applied["status"] == "applied"
    assert len(applied["transfers"]) == 1
    assert applied["transfers"][0]["total_quantity"] == 8
    with pytest.raises(StateError):
        apply_rebalance(db, actor=actor, plan_id=int(plan["id"]))
    with pytest.raises(StateError):
        archive_plan(db, actor=actor, plan_id=int(plan["id"]))


def test_no_headroom_no_suggestions(db: Database, actor: str) -> None:
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=200)
    yard = create_yard(db, actor=actor, name="Only")
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=10)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(bay["id"]), quantity=10)
    plan = create_plan(db, actor=actor, name="Full", as_of=DAY, growth_bp=5000)
    assert plan["total_overflow_units"] == 5
    # no other yard with headroom: suggestions empty, apply still
    # records the decision with zero transfers
    assert rebalance_suggestions(db, int(plan["id"])) == []
    applied = apply_rebalance(db, actor=actor, plan_id=int(plan["id"]))
    assert applied["transfers"] == []


def test_plan_validation(db: Database, actor: str, yards: dict) -> None:
    with pytest.raises(ValidationError):
        create_plan(db, actor=actor, name="X", as_of=DAY, horizon_weeks=0)
    with pytest.raises(ValidationError):
        create_plan(db, actor=actor, name="X", as_of=DAY, growth_bp=-9001)
    plan = create_plan(db, actor=actor, name="Shrink", as_of=DAY, growth_bp=-5000)
    assert plan["total_projected_units"] == 50  # (90+10)/2, uncapped empty
    assert archive_plan(db, actor=actor, plan_id=int(plan["id"]))["status"] == "archived"
    assert get_plan(db, int(plan["id"]))["status"] == "archived"


def test_no_locations_refused(db: Database, actor: str) -> None:
    with pytest.raises(ConflictError) as raised:
        create_plan(db, actor=actor, name="Empty", as_of=DAY)
    assert raised.value.code == "capacity_no_locations"


def test_compare_plans(db: Database, actor: str, yards: dict) -> None:
    first = create_plan(db, actor=actor, name="Flat", as_of=DAY, growth_bp=0)
    second = create_plan(db, actor=actor, name="Growth", as_of=DAY, growth_bp=2000)
    diff = compare_plans(db, int(first["id"]), int(second["id"]))
    assert diff["total_overflow_delta"] == 8
    north = next(row for row in diff["lines"] if row["location_id"] == yards["north_bay"]["id"])
    assert north["change"] == "kept"
    assert north["projected_delta"] == 18  # 90 -> 108
    assert north["overflow_delta"] == 8
    assert north["current_delta"] == 0
