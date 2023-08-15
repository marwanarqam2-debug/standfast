"""Kits: definition, items, availability, explosion, completeness."""

from __future__ import annotations

import pytest

from standfast.components import create_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.kit_reports import kit_availability, kit_availability_by_yard, kit_pick_list
from standfast.kits import (
    create_kit,
    duplicate_kit,
    get_kit,
    get_kit_by_code,
    list_kits,
    remove_kit_item,
    set_kit_item,
    set_kit_status,
    update_kit,
)
from standfast.store import Database
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def _seed(db: Database, actor: str) -> int:
    create_component(
        db,
        actor=actor,
        sku="TUBE-3",
        name="Tube 3m",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
        weight_grams=5000,
    )
    create_component(
        db,
        actor=actor,
        sku="CPLR-RA",
        name="Right-angle coupler",
        category="coupler",
        stock_total=40,
        weekly_hire_rate_cents=50,
        replacement_cost_cents=400,
        weight_grams=1000,
    )
    create_component(
        db,
        actor=actor,
        sku="BD-13",
        name="Board",
        category="board",
        stock_total=30,
        weekly_hire_rate_cents=80,
        replacement_cost_cents=900,
        weight_grams=8000,
    )
    kit = create_kit(db, actor=actor, code="tower-6", name="6 m tower", discount_bp=1000)
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="TUBE-3", quantity=8)
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="CPLR-RA", quantity=16)
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="BD-13", quantity=6)
    return int(kit["id"])


def test_kit_definition_and_items(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    kit = get_kit(db, kit_id)
    assert kit["code"] == "TOWER-6"
    assert kit["item_count"] == 3
    assert kit["units_per_kit"] == 30
    assert kit["weight_grams_per_kit"] == 8 * 5000 + 16 * 1000 + 6 * 8000
    assert kit["replacement_value_cents"] == 8 * 1000 + 16 * 400 + 6 * 900
    assert get_kit_by_code(db, "tower-6")["id"] == kit_id
    assert [k["code"] for k in list_kits(db)] == ["TOWER-6"]
    with pytest.raises(ConflictError) as raised:
        create_kit(db, actor=actor, code="TOWER-6", name="Dupe")
    assert raised.value.code == "kit_code_taken"
    with pytest.raises(ValidationError):
        create_kit(db, actor=actor, code="X-1", name="X", discount_bp=10001)
    updated = update_kit(db, actor=actor, kit_id=kit_id, discount_bp=500)
    assert updated["discount_bp"] == 500
    with pytest.raises(ValidationError):
        update_kit(db, actor=actor, kit_id=kit_id)
    # Re-setting an item replaces its quantity.
    set_kit_item(db, actor=actor, kit_id=kit_id, sku="BD-13", quantity=4)
    assert get_kit(db, kit_id)["units_per_kit"] == 28
    remove_kit_item(db, actor=actor, kit_id=kit_id, sku="BD-13")
    assert get_kit(db, kit_id)["item_count"] == 2
    with pytest.raises(NotFoundError):
        remove_kit_item(db, actor=actor, kit_id=kit_id, sku="BD-13")
    with pytest.raises(NotFoundError):
        set_kit_item(db, actor=actor, kit_id=kit_id, sku="NOPE-1", quantity=1)
    retired = set_kit_status(db, actor=actor, kit_id=kit_id, status="retired")
    assert retired["status"] == "retired"
    with pytest.raises(ConflictError):
        set_kit_status(db, actor=actor, kit_id=kit_id, status="retired")


def test_kit_availability_is_min_over_items(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    # TUBE 100/8=12, CPLR 40/16=2, BD 30/6=5 -> 2 kits, couplers limit.
    result = kit_availability(db, kit_id)
    assert result["available_kits"] == 2
    assert result["limiting_skus"] == ["CPLR-RA"]
    by_sku = {row["sku"]: row for row in result["items"]}
    assert by_sku["TUBE-3"]["kits_supported"] == 12
    assert by_sku["CPLR-RA"]["available"] == 40


def test_kit_pick_list_shortfalls(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    pick = kit_pick_list(db, kit_id, kit_quantity=3)
    rows = {row["sku"]: row for row in pick["items"]}
    assert rows["TUBE-3"]["required"] == 24
    assert rows["TUBE-3"]["shortfall"] == 0
    assert rows["CPLR-RA"]["required"] == 48
    assert rows["CPLR-RA"]["shortfall"] == 8
    assert pick["fulfillable"] is False
    assert kit_pick_list(db, kit_id, kit_quantity=2)["fulfillable"] is True


def test_duplicate_kit(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    copy = duplicate_kit(db, actor=actor, kit_id=kit_id, code="TOWER-6B")
    assert copy["code"] == "TOWER-6B"
    assert copy["discount_bp"] == 1000
    assert copy["item_count"] == 3
    with pytest.raises(ConflictError):
        duplicate_kit(db, actor=actor, kit_id=kit_id, code="TOWER-6B")


def test_kit_availability_by_yard(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    yard = create_yard(db, actor=actor, name="North")
    location = create_location(db, actor=actor, yard_id=yard["id"], code="A1")
    put_away(db, actor=actor, sku="TUBE-3", location_id=location["id"], quantity=16)
    put_away(db, actor=actor, sku="CPLR-RA", location_id=location["id"], quantity=16)
    put_away(db, actor=actor, sku="BD-13", location_id=location["id"], quantity=6)
    rows = kit_availability_by_yard(db, kit_id)
    assert len(rows) == 1
    assert rows[0]["available_kits"] == 1
    assert rows[0]["limiting_skus"] == ["BD-13", "CPLR-RA"]
