"""Repair orders: raising against the damaged pool and provenance."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, get_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.hire_returns import return_items
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database
from standfast.workshop import get_repair_order, list_repair_orders, raise_repair_order
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def _damaged(db: Database, actor: str, damaged: int = 10, stock: int = 50) -> None:
    create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=stock
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = ? WHERE sku = 'BOARD-225'", (damaged,))


def test_raise_claims_damaged_pool_without_moving_it(db: Database, actor: str) -> None:
    _damaged(db, actor, damaged=10)
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=4,
        fault_description="split ends",
        priority="high",
        labour_rate_cents_per_hour=4500,
        raised_on=date(2026, 1, 6),
    )
    assert order["reference"] == "RO-000001"
    assert order["status"] == "queued"
    assert order["source"] == "stock"
    assert order["parts"] == []
    # The pool has not moved: units are damaged until repaired/scrapped.
    component = get_component(db, "BOARD-225")
    assert component["stock_damaged"] == 10
    assert component["available"] == 40
    # A second order may claim the rest, but no more.
    raise_repair_order(db, actor=actor, sku="BOARD-225", quantity=6, fault_description="warped")
    with pytest.raises(ConflictError) as exc:
        raise_repair_order(
            db, actor=actor, sku="BOARD-225", quantity=1, fault_description="one too many"
        )
    assert exc.value.code == "repair_exceeds_damaged"
    assert len(list_repair_orders(db, status="queued")) == 2
    assert len(list_repair_orders(db, sku="BOARD-225")) == 2
    assert get_repair_order(db, int(order["id"]))["priority"] == "high"


def test_raise_validation(db: Database, actor: str) -> None:
    _damaged(db, actor)
    with pytest.raises(ValidationError):
        raise_repair_order(db, actor=actor, sku="BOARD-225", quantity=0, fault_description="x")
    with pytest.raises(ValidationError):
        raise_repair_order(db, actor=actor, sku="BOARD-225", quantity=1, fault_description=" ")
    with pytest.raises(ValidationError):
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            priority="whenever",
        )
    with pytest.raises(NotFoundError):
        raise_repair_order(db, actor=actor, sku="NOPE-1", quantity=1, fault_description="x")
    with pytest.raises(ValidationError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="hire",
        )
    assert exc.value.code == "repair_source_id_required"
    with pytest.raises(ValidationError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="stock",
            source_hire_id=1,
        )
    assert exc.value.code == "repair_source_mismatch"


def test_raise_from_hire_source(db: Database, actor: str) -> None:
    create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=50
    )
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=50)
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=20)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    return_items(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        sku="BOARD-225",
        returned=17,
        damaged=3,
        return_date=date(2026, 1, 20),
    )
    assert get_component(db, "BOARD-225")["stock_damaged"] == 3
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=3,
        fault_description="returned split",
        source="hire",
        source_hire_id=int(hire["id"]),
    )
    assert order["source_hire_reference"] == hire["reference"]
    with pytest.raises(ValidationError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="TUBE-48",
            quantity=1,
            fault_description="x",
            source="hire",
            source_hire_id=int(hire["id"]),
        )
    assert exc.value.code == "repair_component_not_on_hire"
    with pytest.raises(NotFoundError):
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="inspection",
            source_inspection_id=99,
        )


def test_raise_from_quarantine_conserves_locations(db: Database, actor: str) -> None:
    from standfast.analytics.yard import reconciliation_report

    _damaged(db, actor, damaged=10)
    yard = create_yard(db, actor=actor, name="North Yard")
    quarantine = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine"
    )
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1")
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    with pytest.raises(ValidationError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            from_location_id=int(bay["id"]),
        )
    assert exc.value.code == "repair_location_not_quarantine"
    with pytest.raises(ConflictError):
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=11,
            fault_description="x",
            from_location_id=int(quarantine["id"]),
        )
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=4,
        fault_description="split ends",
        from_location_id=int(quarantine["id"]),
    )
    assert order["from_location_code"] == "Q1"
    rows = {(row["sku"], row["condition_pool"]): row for row in reconciliation_report(db)}
    damaged_row = rows[("BOARD-225", "damaged")]
    # Pool still expects 10 damaged in yards; 6 shelved, 4 in the workshop.
    assert damaged_row["expected_in_yards"] == 10
    assert damaged_row["located"] == 6
    assert damaged_row["unlocated"] == 4


def test_repair_lifecycle_transitions(db: Database, actor: str) -> None:
    from standfast.errors import StateError
    from standfast.workshop import (
        await_parts,
        reprioritise_repair_order,
        resume_repair_order,
        start_repair_order,
    )

    _damaged(db, actor)
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=2,
        fault_description="split",
        raised_on=date(2026, 1, 6),
    )
    order_id = int(order["id"])
    with pytest.raises(StateError):
        await_parts(db, actor=actor, repair_order_id=order_id)
    with pytest.raises(ValidationError):
        start_repair_order(db, actor=actor, repair_order_id=order_id, started_on=date(2026, 1, 5))
    started = start_repair_order(
        db, actor=actor, repair_order_id=order_id, started_on=date(2026, 1, 7)
    )
    assert started["status"] == "in_progress"
    assert started["started_on"] == "2026-01-07"
    with pytest.raises(StateError):
        start_repair_order(db, actor=actor, repair_order_id=order_id)
    assert await_parts(db, actor=actor, repair_order_id=order_id)["status"] == "awaiting_parts"
    assert resume_repair_order(db, actor=actor, repair_order_id=order_id)["status"] == "in_progress"
    bumped = reprioritise_repair_order(db, actor=actor, repair_order_id=order_id, priority="urgent")
    assert bumped["priority"] == "urgent"


def test_cancel_releases_claim_and_returns_to_quarantine(db: Database, actor: str) -> None:
    from standfast.analytics.yard import reconciliation_report
    from standfast.errors import StateError
    from standfast.workshop import cancel_repair_order

    _damaged(db, actor, damaged=10)
    yard = create_yard(db, actor=actor, name="North Yard")
    quarantine = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine"
    )
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=10,
        fault_description="all split",
        from_location_id=int(quarantine["id"]),
    )
    cancelled = cancel_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), reason="boards beyond saving"
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["returned_to_location"] is True
    rows = {(r["sku"], r["condition_pool"]): r for r in reconciliation_report(db)}
    assert rows[("BOARD-225", "damaged")]["located"] == 10
    assert rows[("BOARD-225", "damaged")]["unlocated"] == 0
    # The claim is released: the whole pool can be raised again.
    raise_repair_order(db, actor=actor, sku="BOARD-225", quantity=10, fault_description="retry")
    with pytest.raises(StateError):
        cancel_repair_order(
            db, actor=actor, repair_order_id=int(order["id"]), reason="already cancelled"
        )
    with pytest.raises(ValidationError):
        cancel_repair_order(db, actor=actor, repair_order_id=2, reason=" ")


def test_direct_repair_cannot_bypass_open_order(db: Database, actor: str) -> None:
    from standfast.catalogue import repair_stock

    _damaged(db, actor, damaged=10)
    raise_repair_order(db, actor=actor, sku="BOARD-225", quantity=7, fault_description="split")
    # Three unclaimed units may still be repaired directly.
    repaired = repair_stock(db, actor=actor, sku="BOARD-225", quantity=3)
    assert repaired["stock_damaged"] == 7
    with pytest.raises(ConflictError) as exc:
        repair_stock(db, actor=actor, sku="BOARD-225", quantity=1)
    assert exc.value.code == "repair_claimed_by_workshop"


def test_raise_unknowns_and_source_mismatches(db: Database, actor: str) -> None:
    _damaged(db, actor)
    with pytest.raises(NotFoundError):
        get_repair_order(db, 99)
    with pytest.raises(NotFoundError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            from_location_id=99,
        )
    assert exc.value.code == "location_not_found"
    with pytest.raises(ValidationError):
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="hire",
            source_inspection_id=1,
        )
    with pytest.raises(ValidationError):
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="inspection",
        )
    with pytest.raises(NotFoundError) as exc:
        raise_repair_order(
            db,
            actor=actor,
            sku="BOARD-225",
            quantity=1,
            fault_description="x",
            source="hire",
            source_hire_id=99,
        )
    assert exc.value.code == "hire_not_found"


def test_cancel_when_quarantine_no_longer_usable(db: Database, actor: str) -> None:
    from standfast.workshop import cancel_repair_order
    from standfast.yards import set_location_status

    _damaged(db, actor, damaged=10)
    yard = create_yard(db, actor=actor, name="North Yard")
    quarantine = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine"
    )
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=10,
        fault_description="split",
        from_location_id=int(quarantine["id"]),
    )
    # The quarantine bay is blocked while the boards are in the workshop.
    set_location_status(db, actor=actor, location_id=int(quarantine["id"]), status="blocked")
    cancelled = cancel_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), reason="workshop closed"
    )
    assert cancelled["returned_to_location"] is False
    assert get_component(db, "BOARD-225")["stock_damaged"] == 10
