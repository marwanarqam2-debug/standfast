"""Tagged units: registration conservation, scans, reports."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.components import create_component, get_component
from standfast.errors import ConflictError, StateError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database
from standfast.tagged_reports import (
    missing_tagged_units,
    scan_history,
    stale_tagged_units,
    tagged_by_yard,
    tagged_summary,
)
from standfast.tagged_units import (
    get_tagged_unit,
    list_tagged_units,
    register_tagged_range,
    register_tagged_unit,
    scan_tagged_unit,
)
from standfast.yards import create_location, create_yard


def _seed(db: Database, actor: str, stock: int = 3) -> None:
    create_component(
        db,
        actor=actor,
        sku="HOIST-1",
        name="Hoist",
        category="access",
        stock_total=stock,
        weekly_hire_rate_cents=500,
        replacement_cost_cents=90000,
    )


def test_register_names_pool_without_creating_stock(db: Database, actor: str) -> None:
    _seed(db, actor)
    unit = register_tagged_unit(db, actor=actor, code="tag-001", sku="HOIST-1", serial="SN-1")
    assert unit["code"] == "TAG-001"
    assert unit["status"] == "in_yard"
    assert get_component(db, "HOIST-1")["stock_total"] == 3
    with pytest.raises(ConflictError) as raised:
        register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    assert raised.value.code == "tag_code_taken"
    with pytest.raises(ConflictError) as raised:
        register_tagged_unit(db, actor=actor, code="TAG-002", sku="HOIST-1", serial="SN-1")
    assert raised.value.code == "serial_taken"
    register_tagged_unit(db, actor=actor, code="TAG-002", sku="HOIST-1")
    register_tagged_unit(db, actor=actor, code="TAG-003", sku="HOIST-1")
    with pytest.raises(ConflictError) as raised:
        register_tagged_unit(db, actor=actor, code="TAG-004", sku="HOIST-1")
    assert raised.value.code == "tag_exceeds_pool"
    assert [u["code"] for u in list_tagged_units(db, status="in_yard")] == [
        "TAG-001",
        "TAG-002",
        "TAG-003",
    ]
    history = get_tagged_unit(db, unit["id"])["scan_events"]
    assert [event["event"] for event in history] == ["register"]


def _hire(db: Database, actor: str, quantity: int = 2) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        start_date=date(2027, 1, 4),
        expected_end_date=date(2027, 1, 18),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="HOIST-1", quantity=quantity)
    reserve_hire(db, actor=actor, hire_id=hire["id"])
    return int(hire["id"])


def test_scan_out_in_and_line_cap(db: Database, actor: str) -> None:
    _seed(db, actor)
    units = [
        register_tagged_unit(db, actor=actor, code=f"TAG-00{i}", sku="HOIST-1") for i in (1, 2, 3)
    ]
    hire_id = _hire(db, actor, quantity=2)
    out = scan_tagged_unit(db, actor=actor, unit_id=units[0]["id"], event="out", hire_id=hire_id)
    assert out["status"] == "on_hire" and out["hire_id"] == hire_id
    scan_tagged_unit(db, actor=actor, unit_id=units[1]["id"], event="out", hire_id=hire_id)
    with pytest.raises(ConflictError) as raised:
        scan_tagged_unit(db, actor=actor, unit_id=units[2]["id"], event="out", hire_id=hire_id)
    assert raised.value.code == "scan_exceeds_hire_line"
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    assert missing_tagged_units(db, as_of=date(2027, 1, 10)) == []
    missing = missing_tagged_units(db, as_of=date(2027, 1, 25))
    assert [row["code"] for row in missing] == ["TAG-001", "TAG-002"]
    assert missing[0]["days_overdue"] == 7
    back = scan_tagged_unit(db, actor=actor, unit_id=units[0]["id"], event="in")
    assert back["status"] == "in_yard" and back["hire_id"] is None
    with pytest.raises(StateError):
        scan_tagged_unit(db, actor=actor, unit_id=units[0]["id"], event="in")
    events = [row["event"] for row in scan_history(db, code="TAG-001")]
    assert events == ["in", "out", "register"]


def test_scan_condition_moves_pool_counters(db: Database, actor: str) -> None:
    _seed(db, actor)
    unit = register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    damaged = scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="damage")
    assert damaged["status"] == "damaged"
    assert get_component(db, "HOIST-1")["stock_damaged"] == 1
    repaired = scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="in")
    assert repaired["status"] == "in_yard"
    assert get_component(db, "HOIST-1")["stock_damaged"] == 0
    scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="lost")
    component = get_component(db, "HOIST-1")
    assert component["stock_lost"] == 1 and component["available"] == 2
    scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="found")
    assert get_component(db, "HOIST-1")["stock_lost"] == 0
    scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="inspection")
    retired = scan_tagged_unit(db, actor=actor, unit_id=unit["id"], event="retire")
    assert retired["status"] == "retired"
    assert get_component(db, "HOIST-1")["stock_total"] == 2
    summary = tagged_summary(db)
    assert summary["by_status"] == {
        "in_yard": 0,
        "on_hire": 0,
        "damaged": 0,
        "lost": 0,
        "retired": 1,
    }
    assert summary["reconciles"] is True
    assert stale_tagged_units(db, as_of=date(2027, 1, 1), stale_days=0) == []


def test_register_range_atomic(db: Database, actor: str) -> None:
    _seed(db, actor, stock=5)
    units = register_tagged_range(
        db, actor=actor, code_prefix="TAG-", start=1, count=3, sku="HOIST-1"
    )
    assert [unit["code"] for unit in units] == ["TAG-001", "TAG-002", "TAG-003"]
    with pytest.raises(ConflictError) as raised:
        register_tagged_range(db, actor=actor, code_prefix="TAG-", start=3, count=2, sku="HOIST-1")
    assert raised.value.code == "tag_code_taken"
    assert len(list_tagged_units(db)) == 3  # nothing half-registered
    with pytest.raises(ConflictError) as raised:
        register_tagged_range(db, actor=actor, code_prefix="TAG-", start=10, count=3, sku="HOIST-1")
    assert raised.value.code == "tag_exceeds_pool"


def test_relocate_scan_and_by_yard(db: Database, actor: str) -> None:
    _seed(db, actor)
    unit = register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    yard = create_yard(db, actor=actor, name="North")
    location = create_location(db, actor=actor, yard_id=yard["id"], code="B2")
    moved = scan_tagged_unit(
        db,
        actor=actor,
        unit_id=unit["id"],
        event="in",
        yard_location_id=location["id"],
    )
    assert moved["status"] == "in_yard"
    assert moved["yard_location_id"] == location["id"]
    rows = tagged_by_yard(db)
    north = next(row for row in rows if row["yard_name"] == "North")
    assert north["in_yard_units"] == 1


def test_component_show_tagged_counts(db: Database, actor: str) -> None:
    _seed(db, actor, stock=5)
    register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    shown = get_component(db, "HOIST-1")
    assert shown["tagged_units"] == 1
    assert shown["tagged_in_yard"] == 1
    assert shown["untagged_pool"] == 4
