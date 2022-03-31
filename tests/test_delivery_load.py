"""Load planning: payload boundaries, excess and unknown weights."""

from __future__ import annotations

import pytest
from tests.test_deliveries import DAY, plan, seed_hire

from standfast.catalogue import create_component
from standfast.deliveries import plan_delivery
from standfast.delivery_load import assess_load, load_plan
from standfast.errors import NotFoundError
from standfast.store import Database
from standfast.workforce import create_vehicle


def test_load_plan_fits_and_reports_weight(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)  # 50x12kg + 20x10kg = 800 kg
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    delivery = plan(db, actor, hire_id=hire_id, vehicle_id=int(vehicle["id"]))
    result = load_plan(db, delivery_id=int(delivery["id"]))
    assert result["fits"] is True
    assert result["total_weight_grams"] == 800000
    assert result["payload_grams"] == 3500000
    assert result["excess_grams"] == 0
    assert result["weights_complete"] is True
    assert result["vehicle_registration"] == "SF24 ABC"


def test_exact_payload_boundary(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    exact = create_vehicle(db, actor=actor, registration="SF24 EXA", payload_kg=800)
    delivery = plan(db, actor, hire_id=hire_id)
    result = load_plan(db, delivery_id=int(delivery["id"]), vehicle_id=int(exact["id"]))
    assert result["fits"] is True  # exactly at payload fits
    assert result["excess_grams"] == 0
    under = create_vehicle(db, actor=actor, registration="SF24 UND", payload_kg=799)
    result = load_plan(db, delivery_id=int(delivery["id"]), vehicle_id=int(under["id"]))
    assert result["fits"] is False
    assert result["excess_grams"] == 1000  # exact excess, to the gram


def test_unrecorded_payload_and_no_vehicle(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    delivery = plan(db, actor, hire_id=hire_id)
    result = load_plan(db, delivery_id=int(delivery["id"]))
    assert result["fits"] is None
    assert result["payload_recorded"] is False
    assert result["vehicle_id"] is None
    mystery = create_vehicle(db, actor=actor, registration="SF24 ???")
    result = load_plan(db, delivery_id=int(delivery["id"]), vehicle_id=int(mystery["id"]))
    assert result["fits"] is None
    assert result["payload_kg"] == 0
    with pytest.raises(NotFoundError):
        load_plan(db, delivery_id=999)
    with pytest.raises(NotFoundError):
        load_plan(db, delivery_id=int(delivery["id"]), vehicle_id=999)


def test_unknown_component_weight_flagged(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    create_component(
        db, actor=actor, sku="COUPLER-01", name="Coupler", category="coupler", stock_total=100
    )
    from standfast.hires import add_line

    # Coupler has no recorded weight; add it via a transfer instead of the hire.
    from standfast.yards import create_yard

    north = create_yard(db, actor=actor, name="North Yard")
    south = create_yard(db, actor=actor, name="South Yard")
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    delivery = plan_delivery(
        db,
        actor=actor,
        kind="transfer",
        scheduled_date=DAY,
        window_start="08:00",
        window_end="10:00",
        from_yard_id=int(north["id"]),
        to_yard_id=int(south["id"]),
        vehicle_id=int(vehicle["id"]),
        lines=[("COUPLER-01", 100), ("BOARD-225", 10)],
    )
    result = load_plan(db, delivery_id=int(delivery["id"]))
    assert result["unknown_weight_skus"] == ["COUPLER-01"]
    assert result["weights_complete"] is False
    assert result["total_weight_grams"] == 120000  # known weight only
    assert hire_id == 1
    assert add_line is not None


def test_assess_load_quantity_keys() -> None:
    lines = [
        {"sku": "A", "weight_grams": 1000, "quantity": 10, "loaded_quantity": 4},
        {"sku": "B", "weight_grams": 0, "quantity": 5, "loaded_quantity": 0},
    ]
    planned = assess_load(lines, payload_kg=10)
    assert planned["fits"] is True
    assert planned["unknown_weight_skus"] == ["B"]
    loaded = assess_load(lines, payload_kg=3, quantity_key="loaded_quantity")
    assert loaded["total_weight_grams"] == 4000
    assert loaded["excess_grams"] == 1000
    assert loaded["unknown_weight_skus"] == []  # none loaded, none unknown


def test_split_suggestion_when_over_payload(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)  # 800 kg total
    small = create_vehicle(db, actor=actor, registration="SF24 SML", payload_kg=500)
    delivery = plan(db, actor, hire_id=hire_id, vehicle_id=int(small["id"]))
    result = load_plan(db, delivery_id=int(delivery["id"]))
    assert result["fits"] is False
    assert result["excess_grams"] == 300000
    suggestion = result["split_suggestion"]
    assert suggestion["trips_needed"] == 2
    trips = suggestion["trips"]
    assert all(trip["total_weight_grams"] <= 500000 for trip in trips)
    carried = {}
    for trip in trips:
        for line in trip["lines"]:
            carried[line["sku"]] = carried.get(line["sku"], 0) + line["quantity"]
    assert carried == {"BOARD-225": 50, "TUBE-48-3M": 20}  # nothing lost or invented


def test_suggest_trips_edges() -> None:
    from standfast.delivery_load import suggest_trips

    lines = [
        {"sku": "HEAVY", "weight_grams": 600000, "quantity": 2},
        {"sku": "LIGHT", "weight_grams": 1000, "quantity": 10},
        {"sku": "MYSTERY", "weight_grams": 0, "quantity": 5},
    ]
    suggestion = suggest_trips(lines, payload_kg=500)
    assert suggestion["impossible_skus"] == ["HEAVY"]
    assert suggestion["trips_needed"] is None
    assert suggestion["unknown_weight_skus"] == ["MYSTERY"]
    assert suggestion["trips"][0]["total_quantity"] == 15
    assert suggest_trips(lines, payload_kg=None)["trips_needed"] is None
    assert suggest_trips(lines, payload_kg=0)["reason"] == "vehicle payload is not recorded"
    huge = [{"sku": "BOARD", "weight_grams": 12000, "quantity": 100000}]
    suggestion = suggest_trips(huge, payload_kg=500)
    assert suggestion["trips"] == []
    assert "more than 500 trips" in suggestion["reason"]
    exact = [{"sku": "BOARD", "weight_grams": 10000, "quantity": 50}]
    suggestion = suggest_trips(exact, payload_kg=500)
    assert suggestion["trips_needed"] == 1
    assert suggestion["trips"][0]["total_weight_grams"] == 500000
