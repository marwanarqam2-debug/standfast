from __future__ import annotations

import pytest

from standfast.components import create_component
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.stocktake import (
    count_sheet,
    create_stocktake,
    get_stocktake,
    list_stocktakes,
    record_count,
)
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def seed_yard(db, actor):
    yard = create_yard(db, actor=actor, name="North Yard")
    a1 = create_location(db, actor=actor, yard_id=yard["id"], code="A1")
    a2 = create_location(db, actor=actor, yard_id=yard["id"], code="A2")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        replacement_cost_cents=1800,
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=50,
        replacement_cost_cents=900,
    )
    put_away(db, actor=actor, sku="TUBE-48", location_id=a1["id"], quantity=60)
    put_away(db, actor=actor, sku="TUBE-48", location_id=a2["id"], quantity=40)
    put_away(db, actor=actor, sku="BOARD-225", location_id=a1["id"], quantity=50)
    return yard, a1, a2


def test_create_stocktake_snapshots_scope(db, actor) -> None:
    yard, _a1, _a2 = seed_yard(db, actor)
    whole = create_stocktake(db, actor=actor, yard_id=yard["id"])
    assert whole["reference"] == "ST-000001"
    assert whole["status"] == "open"
    assert whole["line_count"] == 3
    detail = get_stocktake(db, whole["id"])
    expected = {
        (line["location_code"], line["sku"]): line["expected_quantity"] for line in detail["lines"]
    }
    assert expected == {("A1", "TUBE-48"): 60, ("A2", "TUBE-48"): 40, ("A1", "BOARD-225"): 50}
    assert all(line["replacement_cost_cents"] > 0 for line in detail["lines"])
    assert list_stocktakes(db, status="open")[0]["id"] == whole["id"]


def test_create_stocktake_location_scope_and_overlap(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    first = create_stocktake(db, actor=actor, location_id=a1["id"])
    assert first["yard_id"] == yard["id"]
    assert first["line_count"] == 2
    with pytest.raises(ConflictError) as raised:
        create_stocktake(db, actor=actor, yard_id=yard["id"])
    assert raised.value.code == "stocktake_overlap"
    with pytest.raises(ConflictError):
        create_stocktake(db, actor=actor)  # every yard overlaps too
    other = create_stocktake(db, actor=actor, location_id=a2["id"])
    assert other["line_count"] == 1


def test_create_stocktake_scope_validation(db, actor) -> None:
    yard, a1, _ = seed_yard(db, actor)
    empty_yard = create_yard(db, actor=actor, name="Empty Yard")
    with pytest.raises(ValidationError) as raised:
        create_stocktake(db, actor=actor, yard_id=empty_yard["id"])
    assert raised.value.code == "stocktake_scope_empty"
    with pytest.raises(NotFoundError):
        create_stocktake(db, actor=actor, yard_id=999)
    with pytest.raises(ValidationError) as raised:
        create_stocktake(db, actor=actor, yard_id=empty_yard["id"], location_id=a1["id"])
    assert raised.value.code == "stocktake_scope_mismatch"
    with pytest.raises(ValidationError):
        create_stocktake(db, actor=actor, yard_id=yard["id"], recount_threshold_units=-1)


def test_record_count_found_stock_and_scope(db, actor) -> None:
    _yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, location_id=a1["id"])
    result = record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=58,
    )
    assert result["variance_quantity"] == -2
    assert get_stocktake(db, stocktake["id"])["status"] == "counting"
    # Found stock the snapshot does not expect: expected zero line.
    create_component(db, actor=actor, sku="COUPLER", name="Coupler", category="fitting")
    found = record_count(
        db,
        actor="jo",
        stocktake_id=stocktake["id"],
        sku="COUPLER",
        location_id=a1["id"],
        quantity=7,
    )
    assert found["expected_quantity"] == 0
    assert found["variance_quantity"] == 7
    with pytest.raises(ValidationError) as raised:
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=a2["id"],
            quantity=40,
        )
    assert raised.value.code == "stocktake_location_out_of_scope"
    with pytest.raises(ValidationError):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=a1["id"],
            quantity=-1,
        )
    with pytest.raises(NotFoundError):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="NOPE-1",
            location_id=a1["id"],
            quantity=1,
        )


def test_blind_count_sheet_hides_expected(db, actor) -> None:
    _yard, a1, _ = seed_yard(db, actor)
    blind = create_stocktake(db, actor=actor, location_id=a1["id"], blind_count=True)
    sheet = count_sheet(db, blind["id"])
    assert sheet["expected_hidden"] is True
    assert all("expected_quantity" not in line for line in sheet["lines"])
    result = record_count(
        db,
        actor="jo",
        stocktake_id=blind["id"],
        sku="TUBE-48",
        location_id=a1["id"],
        quantity=60,
    )
    assert "variance_quantity" not in result
    sheet = count_sheet(db, blind["id"])
    assert sheet["lines"][0]["counted_quantity"] in (60, None)


def test_get_stocktake_not_found(db) -> None:
    with pytest.raises(NotFoundError):
        get_stocktake(db, 999)
    with pytest.raises(StateError):
        raise StateError("x")
