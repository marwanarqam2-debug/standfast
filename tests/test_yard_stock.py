"""Yard stock movements: put-away, pick, move and reconciliation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard, set_location_status


def seed(db: Database, actor: str, *, stock: int = 100, capacity: int = 0) -> tuple[int, int]:
    """A yard with one bay and 100 boards; returns (yard_id, location_id)."""
    yard = create_yard(db, actor=actor, name="North Yard")
    bay = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=capacity
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=stock,
        weight_grams=12000,
    )
    return int(yard["id"]), int(bay["id"])


def test_put_away_locates_units_and_reports_unlocated(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    row = put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=40)
    assert row["quantity"] == 40
    assert row["located_total"] == 40
    assert row["expected_in_yards"] == 100
    assert row["unlocated"] == 60
    assert row["location_code"] == "A1"
    row = put_away(db, actor=actor, sku="board-225", location_id=bay, quantity=60)
    assert row["quantity"] == 100
    assert row["unlocated"] == 0


def test_put_away_cannot_locate_more_than_expected(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_exceeds_stock"
    assert "only 100 are expected in yards (0 unlocated)" in excinfo.value.message


def test_put_away_respects_capacity_exactly(db: Database, actor: str) -> None:
    _, bay = seed(db, actor, capacity=50)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=50)
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_capacity_exceeded"
    assert "exceed capacity by 1" in excinfo.value.message


def test_put_away_validation_and_unknowns(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    with pytest.raises(ValidationError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=0)
    with pytest.raises(ValidationError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1, pool="lost")
    with pytest.raises(NotFoundError):
        put_away(db, actor=actor, sku="NOPE-1", location_id=bay, quantity=1)
    with pytest.raises(NotFoundError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=999, quantity=1)
    set_location_status(db, actor=actor, location_id=bay, status="blocked")
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_not_active"


def test_expected_in_yards_excludes_on_hire_but_not_reserved(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=30)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    # Reserved boards are still physically in the yard: all 100 locate.
    row = put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    assert row["expected_in_yards"] == 100
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    # Now 30 are out; locating even one more would exceed the 70 expected.
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert "only 70 are expected in yards (-30 unlocated)" in excinfo.value.message


def test_damaged_pool_put_away_bounded_by_damaged_stock(db: Database, actor: str) -> None:
    yard_id, _ = seed(db, actor)
    quarantine = create_location(db, actor=actor, yard_id=yard_id, code="Q1", kind="quarantine")
    with pytest.raises(ConflictError):
        put_away(
            db,
            actor=actor,
            sku="BOARD-225",
            location_id=int(quarantine["id"]),
            quantity=1,
            pool="damaged",
        )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 5 WHERE sku = 'BOARD-225'")
    row = put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=5,
        pool="damaged",
    )
    assert row["expected_in_yards"] == 5
    assert row["unlocated"] == 0
