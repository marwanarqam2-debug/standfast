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
