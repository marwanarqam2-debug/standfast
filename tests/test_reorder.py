"""Reorder points and suggestions: exact arithmetic at the boundaries."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.purchasing import reorder_suggestions
from standfast.catalogue import create_component, create_customer, set_reorder_point
from standfast.errors import NotFoundError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.purchasing import (
    add_purchase_order_line,
    create_purchase_order,
    send_purchase_order,
)
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price


def test_reorder_point_on_create_and_set(db: Database, actor: str) -> None:
    component = create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=50,
        reorder_point=20,
    )
    assert component["reorder_point"] == 20
    updated = set_reorder_point(db, actor=actor, sku="TUBE-48", reorder_point=0)
    assert updated["reorder_point"] == 0
    with pytest.raises(ValidationError):
        set_reorder_point(db, actor=actor, sku="TUBE-48", reorder_point=-1)
    with pytest.raises(NotFoundError):
        set_reorder_point(db, actor=actor, sku="NOPE-1", reorder_point=1)
    with pytest.raises(ValidationError):
        create_component(
            db, actor=actor, sku="BOARD-1", name="Board", category="board", reorder_point=-5
        )


def _stocked(db: Database, actor: str, *, stock: int, reorder_point: int) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=stock,
        reorder_point=reorder_point,
    )


def test_no_suggestion_at_or_above_point(db: Database, actor: str) -> None:
    _stocked(db, actor, stock=20, reorder_point=20)
    assert reorder_suggestions(db) == []  # exactly at the point: covered
    _stocked_board = create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=0,
        reorder_point=0,
    )
    assert _stocked_board["reorder_point"] == 0
    assert reorder_suggestions(db) == []  # zero point: not configured


def test_suggestion_below_point_with_preferred_supplier(db: Database, actor: str) -> None:
    _stocked(db, actor, stock=12, reorder_point=20)
    slow = create_supplier(db, actor=actor, name="SlowCo")
    fast = create_supplier(db, actor=actor, name="FastCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(slow["id"]),
        sku="TUBE-48",
        unit_price_cents=1500,
        lead_days=14,
    )
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(fast["id"]),
        sku="TUBE-48",
        unit_price_cents=1600,
        lead_days=3,
    )
    rows = reorder_suggestions(db)
    assert len(rows) == 1
    row = rows[0]
    assert row["sku"] == "TUBE-48"
    assert row["available"] == 12
    assert row["on_order"] == 0
    assert row["suggested_quantity"] == 8
    # Cheapest supplier wins the suggestion, lead time shown alongside.
    assert row["supplier_name"] == "SlowCo"
    assert row["unit_price_cents"] == 1500
    assert row["lead_days"] == 14
    assert row["estimated_cost_cents"] == 8 * 1500


def test_committed_demand_counts_against_availability(db: Database, actor: str) -> None:
    _stocked(db, actor, stock=30, reorder_point=20)
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=15)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    rows = reorder_suggestions(db)
    assert len(rows) == 1
    row = rows[0]
    assert row["serviceable_on_hand"] == 30
    assert row["committed_demand"] == 15
    assert row["available"] == 15
    assert row["suggested_quantity"] == 5  # buffer of 20 after the hire
    assert row["supplier_name"] is None  # nobody prices it yet
    assert row["estimated_cost_cents"] is None


def test_on_order_stock_covers_the_gap(db: Database, actor: str) -> None:
    _stocked(db, actor, stock=12, reorder_point=20)
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1800,
        lead_days=5,
    )
    order = create_purchase_order(db, actor=actor, supplier_id=int(supplier["id"]))
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=8
    )
    # A draft order is not on-order stock yet.
    assert reorder_suggestions(db)[0]["suggested_quantity"] == 8
    send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    assert reorder_suggestions(db) == []  # 12 available + 8 on order = point


def test_suggestion_rounds_up_to_minimum_order(db: Database, actor: str) -> None:
    _stocked(db, actor, stock=18, reorder_point=20)
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1800,
        lead_days=5,
        minimum_order_quantity=25,
    )
    row = reorder_suggestions(db)[0]
    assert row["shortfall_quantity"] == 2
    assert row["suggested_quantity"] == 25
    assert row["estimated_cost_cents"] == 25 * 1800
