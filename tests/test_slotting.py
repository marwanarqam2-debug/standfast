"""Yard slotting: pick frequency, exact shortfall, draft transfers."""

from __future__ import annotations

import pytest

from standfast.catalogue import create_component
from standfast.errors import StateError, ValidationError
from standfast.slotting import (
    apply_slotting_plan,
    archive_slotting_plan,
    create_slotting_plan,
    get_slotting_plan,
    list_slotting_plans,
    pick_frequency,
    slotting_summary,
)
from standfast.store import Database
from standfast.transfers import get_transfer
from standfast.yard_stock import pick, put_away
from standfast.yards import create_location, create_yard


@pytest.fixture
def yards(db: Database, actor: str) -> dict:
    north = create_yard(db, actor=actor, name="North")
    south = create_yard(db, actor=actor, name="South")
    north_bay = create_location(db, actor=actor, yard_id=int(north["id"]), code="A1")
    south_bay = create_location(db, actor=actor, yard_id=int(south["id"]), code="B1")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=200)
    create_component(
        db, actor=actor, sku="BOARD-1", name="Board", category="board", stock_total=100
    )
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(north_bay["id"]), quantity=60)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(south_bay["id"]), quantity=80)
    put_away(db, actor=actor, sku="BOARD-1", location_id=int(north_bay["id"]), quantity=50)
    return {"north": north, "south": south, "north_bay": north_bay, "south_bay": south_bay}


def test_pick_frequency_exact(db: Database, actor: str, yards: dict) -> None:
    pick(db, actor=actor, sku="TUBE-1", location_id=int(yards["north_bay"]["id"]), quantity=40)
    pick(db, actor=actor, sku="TUBE-1", location_id=int(yards["north_bay"]["id"]), quantity=10)
    pick(db, actor=actor, sku="BOARD-1", location_id=int(yards["north_bay"]["id"]), quantity=50)
    rows = pick_frequency(db, yard_id=int(yards["north"]["id"]))
    by_sku = {row["sku"]: row for row in rows}
    assert by_sku["TUBE-1"]["pick_events"] == 2
    assert by_sku["TUBE-1"]["pick_quantity"] == 50
    assert by_sku["TUBE-1"]["velocity_bp"] == 5000
    assert by_sku["BOARD-1"]["velocity_bp"] == 5000
    assert pick_frequency(db, yard_id=int(yards["south"]["id"])) == []


def test_plan_covers_shortfall_and_applies_segregated(
    db: Database, actor: str, yards: dict
) -> None:
    # North picks 50 tubes, 10 remain located there: shortfall 40.
    pick(db, actor=actor, sku="TUBE-1", location_id=int(yards["north_bay"]["id"]), quantity=50)
    # Boards picked 50 with none left, but no remote stock: no line.
    pick(db, actor=actor, sku="BOARD-1", location_id=int(yards["north_bay"]["id"]), quantity=50)
    plan = create_slotting_plan(db, actor=actor, yard_id=int(yards["north"]["id"]))
    assert plan["reference"].startswith("SLOT-")
    assert plan["line_count"] == 1
    line = plan["lines"][0]
    assert line["sku"] == "TUBE-1"
    assert line["quantity"] == 40
    assert line["from_yard_name"] == "South"
    assert line["velocity_bp"] == 5000
    with pytest.raises(ValidationError):
        apply_slotting_plan(db, actor=actor, plan_id=int(plan["id"]))
    applied = apply_slotting_plan(db, actor="bea", plan_id=int(plan["id"]))
    assert applied["status"] == "applied"
    assert len(applied["transfer_order_ids"]) == 1
    order = get_transfer(db, applied["transfer_order_ids"][0])
    assert order["status"] == "draft"
    assert order["lines"][0]["quantity"] == 40
    assert get_slotting_plan(db, int(plan["id"]))["lines"][0]["transfer_order_id"] == order["id"]
    with pytest.raises(StateError):
        apply_slotting_plan(db, actor="bea", plan_id=int(plan["id"]))


def test_empty_plan_archives_not_applies(db: Database, actor: str, yards: dict) -> None:
    plan = create_slotting_plan(db, actor=actor, yard_id=int(yards["north"]["id"]))
    assert plan["line_count"] == 0
    with pytest.raises(StateError):
        apply_slotting_plan(db, actor="bea", plan_id=int(plan["id"]))
    archived = archive_slotting_plan(db, actor=actor, plan_id=int(plan["id"]))
    assert archived["status"] == "archived"
    assert [row["id"] for row in list_slotting_plans(db, status="archived")] == [plan["id"]]
    summary = slotting_summary(db)
    assert summary["plans"]["archived"] == 1
    assert summary["draft_lines"] == 0


def test_capacity_headroom_caps_line(db: Database, actor: str) -> None:
    north = create_yard(db, actor=actor, name="North")
    south = create_yard(db, actor=actor, name="South")
    small = create_location(db, actor=actor, yard_id=int(north["id"]), code="A1", capacity_units=55)
    south_bay = create_location(db, actor=actor, yard_id=int(south["id"]), code="B1")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=200)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(small["id"]), quantity=50)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(south_bay["id"]), quantity=80)
    pick(db, actor=actor, sku="TUBE-1", location_id=int(small["id"]), quantity=50)
    plan = create_slotting_plan(db, actor=actor, yard_id=int(north["id"]))
    # Shortfall 50, remote 80, headroom 55: line is 50.
    assert plan["lines"][0]["quantity"] == 50
    with pytest.raises(ValidationError):
        create_slotting_plan(db, actor=actor, yard_id=int(north["id"]), window_days=0)
