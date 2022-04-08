"""Yards and yard locations."""

from __future__ import annotations

import pytest

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database
from standfast.yards import create_yard, get_yard, list_yards, set_yard_status


def test_create_list_and_get_yard(db: Database, actor: str) -> None:
    north = create_yard(db, actor=actor, name="North Yard", address="1 Depot Road")
    south = create_yard(db, actor=actor, name="South Yard")
    assert north["status"] == "active"
    assert north["location_count"] == 0
    assert north["units_stored"] == 0
    assert [y["name"] for y in list_yards(db)] == ["North Yard", "South Yard"]
    assert get_yard(db, int(south["id"]))["name"] == "South Yard"
    assert list_yards(db, status="closed") == []


def test_duplicate_blank_and_unknown_yard(db: Database, actor: str) -> None:
    create_yard(db, actor=actor, name="North Yard")
    with pytest.raises(ConflictError) as excinfo:
        create_yard(db, actor=actor, name="North Yard")
    assert excinfo.value.code == "yard_exists"
    with pytest.raises(ValidationError):
        create_yard(db, actor=actor, name="  ")
    with pytest.raises(NotFoundError) as excinfo:
        get_yard(db, 999)
    assert excinfo.value.exit_code == 1
    with pytest.raises(ValidationError):
        list_yards(db, status="demolished")


def test_close_and_reopen_empty_yard(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North Yard")
    closed = set_yard_status(db, actor=actor, yard_id=int(yard["id"]), status="closed")
    assert closed["status"] == "closed"
    assert [y["name"] for y in list_yards(db, status="closed")] == ["North Yard"]
    reopened = set_yard_status(db, actor=actor, yard_id=int(yard["id"]), status="active")
    assert reopened["status"] == "active"
    with pytest.raises(NotFoundError):
        set_yard_status(db, actor=actor, yard_id=999, status="closed")


def test_yard_with_stock_or_live_delivery_cannot_close(db: Database, actor: str) -> None:
    yard = create_yard(db, actor=actor, name="North Yard")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO yard_locations (yard_id, code, created_at) VALUES (?, 'A1', ?)",
            (yard["id"], db.now_iso()),
        )
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('BOARD-225', 'Scaffold board', 'board', 10, ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO component_locations (component_id, location_id, quantity, updated_at)"
            " VALUES (1, 1, 4, ?)",
            (db.now_iso(),),
        )
    assert get_yard(db, int(yard["id"]))["units_stored"] == 4
    with pytest.raises(ConflictError) as excinfo:
        set_yard_status(db, actor=actor, yard_id=int(yard["id"]), status="closed")
    assert excinfo.value.code == "yard_has_stock"

    empty = create_yard(db, actor=actor, name="South Yard")
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, start_date, expected_end_date,"
            " created_by, created_at) VALUES ('SF-000001', 1, '2026-01-05', '2026-02-02',"
            " 'sam', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO deliveries (reference, kind, hire_id, from_yard_id, scheduled_date,"
            " window_start, window_end, created_by, created_at) VALUES ('DLV-000001',"
            " 'delivery', 1, ?, '2026-01-05', '08:00', '10:00', 'sam', ?)",
            (empty["id"], db.now_iso()),
        )
    with pytest.raises(ConflictError) as excinfo:
        set_yard_status(db, actor=actor, yard_id=int(empty["id"]), status="closed")
    assert excinfo.value.code == "yard_has_live_deliveries"


def test_create_list_and_get_location(db: Database, actor: str) -> None:
    from standfast.yards import create_location, get_location, list_locations

    yard = create_yard(db, actor=actor, name="North Yard")
    other = create_yard(db, actor=actor, name="South Yard")
    bay = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="a1", kind="bay", capacity_units=100
    )
    assert bay["code"] == "A1"  # codes are upper-cased
    assert bay["units_stored"] == 0
    assert bay["capacity_remaining"] == 100
    rack = create_location(db, actor=actor, yard_id=int(yard["id"]), code="RACK-3", kind="rack")
    assert rack["capacity_remaining"] is None  # 0 capacity means no stated limit
    # The same code in another yard is a different place.
    create_location(db, actor=actor, yard_id=int(other["id"]), code="A1")
    assert [loc["code"] for loc in list_locations(db, yard_id=int(yard["id"]))] == ["A1", "RACK-3"]
    assert get_location(db, int(bay["id"]))["yard_name"] == "North Yard"
    assert len(list_locations(db)) == 3
    assert list_locations(db, status="blocked") == []


def test_location_validation_and_duplicates(db: Database, actor: str) -> None:
    from standfast.yards import create_location, get_location, list_locations

    yard = create_yard(db, actor=actor, name="North Yard")
    create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1")
    with pytest.raises(ConflictError) as excinfo:
        create_location(db, actor=actor, yard_id=int(yard["id"]), code="a1")
    assert excinfo.value.code == "location_exists"
    with pytest.raises(ValidationError):
        create_location(db, actor=actor, yard_id=int(yard["id"]), code="B2", kind="shelf")
    with pytest.raises(ValidationError):
        create_location(db, actor=actor, yard_id=int(yard["id"]), code="B2", capacity_units=-1)
    with pytest.raises(NotFoundError):
        create_location(db, actor=actor, yard_id=999, code="B2")
    with pytest.raises(NotFoundError):
        get_location(db, 999)
    with pytest.raises(NotFoundError):
        list_locations(db, yard_id=999)
    with pytest.raises(ValidationError):
        list_locations(db, status="demolished")
    set_yard_status(db, actor=actor, yard_id=int(yard["id"]), status="closed")
    with pytest.raises(ConflictError) as excinfo:
        create_location(db, actor=actor, yard_id=int(yard["id"]), code="B2")
    assert excinfo.value.code == "yard_closed"


def test_location_status_guard_and_capacity_check(db: Database, actor: str) -> None:
    from standfast.yards import (
        check_location_capacity,
        create_location,
        get_location,
        set_location_status,
    )

    yard = create_yard(db, actor=actor, name="North Yard")
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=10)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('BOARD-225', 'Scaffold board', 'board', 10, ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO component_locations (component_id, location_id, quantity, updated_at)"
            " VALUES (1, ?, 7, ?)",
            (bay["id"], db.now_iso()),
        )
    loaded = get_location(db, int(bay["id"]))
    assert loaded["units_stored"] == 7
    assert loaded["capacity_remaining"] == 3
    check_location_capacity(loaded, 3)  # exactly full is allowed
    with pytest.raises(ConflictError) as excinfo:
        check_location_capacity(loaded, 4)
    assert excinfo.value.code == "location_capacity_exceeded"
    assert "exceed capacity by 1" in excinfo.value.message
    with pytest.raises(ValidationError):
        check_location_capacity(loaded, -1)
    with pytest.raises(ConflictError) as excinfo:
        set_location_status(db, actor=actor, location_id=int(bay["id"]), status="blocked")
    assert excinfo.value.code == "location_has_stock"

    empty = create_location(db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine")
    blocked = set_location_status(db, actor=actor, location_id=int(empty["id"]), status="blocked")
    assert blocked["status"] == "blocked"
    check_location_capacity(blocked, 100000)  # unlimited capacity never refuses
    with pytest.raises(NotFoundError):
        set_location_status(db, actor=actor, location_id=999, status="closed")
