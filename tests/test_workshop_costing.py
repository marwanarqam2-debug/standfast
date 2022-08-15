"""Parts consumption and labour costing on repair orders."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, get_component
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database
from standfast.workshop import raise_repair_order, start_repair_order
from standfast.workshop_costing import (
    add_repair_part,
    labour_cost_cents,
    log_labour,
    remove_repair_part,
)
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def _order(db: Database, actor: str) -> int:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=50,
        replacement_cost_cents=2400,
    )
    create_component(
        db,
        actor=actor,
        sku="PIN-01",
        name="End pin",
        category="fitting",
        stock_total=20,
        replacement_cost_cents=150,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 5 WHERE sku = 'BOARD-225'")
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=5,
        fault_description="split ends",
        labour_rate_cents_per_hour=4500,
        raised_on=date(2026, 1, 6),
    )
    start_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), started_on=date(2026, 1, 7)
    )
    return int(order["id"])


def test_parts_consume_serviceable_stock_and_cost(db: Database, actor: str) -> None:
    order_id = _order(db, actor)
    yard = create_yard(db, actor=actor, name="North Yard")
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1")
    put_away(db, actor=actor, sku="PIN-01", location_id=int(bay["id"]), quantity=20)
    order = add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=6)
    # Default unit cost is replacement cost.
    assert order["parts"][0]["unit_cost_cents"] == 150
    assert order["parts_cost_cents"] == 900
    assert order["total_cost_cents"] == 900
    pin = get_component(db, "PIN-01")
    assert pin["stock_total"] == 14
    assert pin["available"] == 14
    from standfast.analytics.yard import reconciliation_report

    rows = {(r["sku"], r["condition_pool"]): r for r in reconciliation_report(db)}
    assert rows[("PIN-01", "serviceable")]["located"] == 14
    assert rows[("PIN-01", "serviceable")]["unlocated"] == 0
    # Merging at the same cost, refusing a different one.
    order = add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=2)
    assert order["parts"][0]["quantity"] == 8
    with pytest.raises(ConflictError) as exc:
        add_repair_part(
            db,
            actor=actor,
            repair_order_id=order_id,
            sku="PIN-01",
            quantity=1,
            unit_cost_cents=100,
        )
    assert exc.value.code == "repair_part_cost_mismatch"


def test_part_cannot_exceed_available(db: Database, actor: str) -> None:
    order_id = _order(db, actor)
    with pytest.raises(ConflictError) as exc:
        add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=21)
    assert exc.value.code == "part_exceeds_available"
    # Damaged boards cannot be cannibalised: only 45 serviceable.
    with pytest.raises(ConflictError):
        add_repair_part(db, actor=actor, repair_order_id=order_id, sku="BOARD-225", quantity=46)
    add_repair_part(db, actor=actor, repair_order_id=order_id, sku="BOARD-225", quantity=45)
    assert get_component(db, "BOARD-225")["stock_total"] == 5


def test_remove_part_returns_stock(db: Database, actor: str) -> None:
    order_id = _order(db, actor)
    add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=6)
    order = remove_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01")
    assert order["parts"] == []
    assert order["parts_cost_cents"] == 0
    assert get_component(db, "PIN-01")["stock_total"] == 20
    with pytest.raises(NotFoundError):
        remove_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01")


def test_labour_costing_half_up(db: Database, actor: str) -> None:
    assert labour_cost_cents(60, 4500) == 4500
    assert labour_cost_cents(30, 4500) == 2250
    assert labour_cost_cents(1, 4500) == 75
    assert labour_cost_cents(1, 100) == 2  # 1.666.. rounds up
    assert labour_cost_cents(1, 90) == 2  # exactly 1.5 rounds half up
    assert labour_cost_cents(1, 30) == 1  # exactly 0.5 rounds half up
    assert labour_cost_cents(0, 4500) == 0
    with pytest.raises(ValidationError):
        labour_cost_cents(-1, 4500)

    order_id = _order(db, actor)
    order = log_labour(db, actor=actor, repair_order_id=order_id, minutes=90)
    assert order["labour_minutes"] == 90
    assert order["labour_cost_cents"] == 6750
    order = log_labour(db, actor=actor, repair_order_id=order_id, minutes=30)
    assert order["labour_cost_cents"] == 9000
    # A new rate reprices all minutes.
    order = log_labour(
        db, actor=actor, repair_order_id=order_id, minutes=60, rate_cents_per_hour=6000
    )
    assert order["labour_minutes"] == 180
    assert order["labour_cost_cents"] == 18000
    add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=2)
    from standfast.workshop import get_repair_order

    order = get_repair_order(db, order_id)
    assert order["total_cost_cents"] == order["labour_cost_cents"] + order["parts_cost_cents"]


def test_costing_requires_started_order(db: Database, actor: str) -> None:
    create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=10
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 2 WHERE sku = 'BOARD-225'")
    order = raise_repair_order(
        db, actor=actor, sku="BOARD-225", quantity=2, fault_description="split"
    )
    with pytest.raises(StateError):
        log_labour(db, actor=actor, repair_order_id=int(order["id"]), minutes=10)
    with pytest.raises(StateError):
        add_repair_part(
            db, actor=actor, repair_order_id=int(order["id"]), sku="BOARD-225", quantity=1
        )


def test_parts_taken_across_shelves_and_unknowns(db: Database, actor: str) -> None:
    order_id = _order(db, actor)
    yard = create_yard(db, actor=actor, name="North Yard")
    first = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1")
    second = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A2")
    put_away(db, actor=actor, sku="PIN-01", location_id=int(first["id"]), quantity=3)
    put_away(db, actor=actor, sku="PIN-01", location_id=int(second["id"]), quantity=5)
    add_repair_part(db, actor=actor, repair_order_id=order_id, sku="PIN-01", quantity=6)
    from standfast.analytics.yard import list_component_locations

    shelves = {
        row["location_code"]: row["quantity"] for row in list_component_locations(db, sku="PIN-01")
    }
    assert shelves == {"A2": 2}  # A1 emptied first, then A2 part-taken
    with pytest.raises(NotFoundError):
        add_repair_part(db, actor=actor, repair_order_id=order_id, sku="NOPE-1", quantity=1)
    with pytest.raises(NotFoundError):
        remove_repair_part(db, actor=actor, repair_order_id=order_id, sku="NOPE-1")
