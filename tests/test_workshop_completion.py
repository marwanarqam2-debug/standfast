"""Completing and scrapping repair orders: pool and shelf conservation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.yard import reconciliation_report
from standfast.catalogue import create_component, get_component
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.workshop import (
    await_parts,
    raise_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order
from standfast.workshop_costing import log_labour
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def _setup(db: Database, actor: str, *, damaged: int = 10, stock: int = 50) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=stock,
        replacement_cost_cents=2400,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = ? WHERE sku = 'BOARD-225'", (damaged,))


def _started(db: Database, actor: str, quantity: int = 4, **kwargs: object) -> int:
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=quantity,
        fault_description="split ends",
        labour_rate_cents_per_hour=4500,
        raised_on=date(2026, 1, 6),
        **kwargs,  # type: ignore[arg-type]
    )
    start_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), started_on=date(2026, 1, 7)
    )
    return int(order["id"])


def test_complete_returns_units_to_available(db: Database, actor: str) -> None:
    _setup(db, actor)
    order_id = _started(db, actor, quantity=4)
    log_labour(db, actor=actor, repair_order_id=order_id, minutes=60)
    finished = complete_repair_order(
        db,
        actor=actor,
        repair_order_id=order_id,
        completed_on=date(2026, 1, 9),
        labour_minutes=30,
    )
    assert finished["status"] == "completed"
    assert finished["outcome"] == "repaired"
    assert finished["labour_minutes"] == 90
    assert finished["labour_cost_cents"] == 6750
    component = get_component(db, "BOARD-225")
    assert component["stock_total"] == 50
    assert component["stock_damaged"] == 6
    assert component["available"] == 44
    with pytest.raises(StateError):
        complete_repair_order(db, actor=actor, repair_order_id=order_id)


def test_complete_from_quarantine_to_bay(db: Database, actor: str) -> None:
    _setup(db, actor)
    yard = create_yard(db, actor=actor, name="North Yard")
    quarantine = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine"
    )
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=44)
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    put_away(db, actor=actor, sku="BOARD-225", location_id=int(bay["id"]), quantity=40)
    order_id = _started(db, actor, quantity=4, from_location_id=int(quarantine["id"]))
    finished = complete_repair_order(
        db,
        actor=actor,
        repair_order_id=order_id,
        completed_on=date(2026, 1, 9),
        to_location_id=int(bay["id"]),
    )
    assert finished["to_location_code"] == "A1"
    rows = {(r["sku"], r["condition_pool"]): r for r in reconciliation_report(db)}
    assert rows[("BOARD-225", "serviceable")]["located"] == 44
    assert rows[("BOARD-225", "serviceable")]["unlocated"] == 0
    assert rows[("BOARD-225", "damaged")]["located"] == 6
    assert rows[("BOARD-225", "damaged")]["unlocated"] == 0


def test_complete_destination_capacity_atomic(db: Database, actor: str) -> None:
    _setup(db, actor)
    yard = create_yard(db, actor=actor, name="North Yard")
    quarantine = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="Q1", kind="quarantine"
    )
    bay = create_location(db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=41)
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    put_away(db, actor=actor, sku="BOARD-225", location_id=int(bay["id"]), quantity=40)
    order_id = _started(db, actor, quantity=4, from_location_id=int(quarantine["id"]))
    with pytest.raises(ConflictError) as exc:
        complete_repair_order(
            db, actor=actor, repair_order_id=order_id, to_location_id=int(bay["id"])
        )
    assert exc.value.code == "location_capacity_exceeded"
    # Nothing moved: still damaged, still in progress.
    assert get_component(db, "BOARD-225")["stock_damaged"] == 10
    from standfast.workshop import get_repair_order

    assert get_repair_order(db, order_id)["status"] == "in_progress"


def test_complete_in_place_moves_shelved_pool(db: Database, actor: str) -> None:
    _setup(db, actor)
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
    order_id = _started(db, actor, quantity=4)
    complete_repair_order(db, actor=actor, repair_order_id=order_id, completed_on=date(2026, 1, 9))
    rows = {(r["sku"], r["condition_pool"]): r for r in reconciliation_report(db)}
    assert rows[("BOARD-225", "damaged")]["located"] == 6
    assert rows[("BOARD-225", "serviceable")]["located"] == 4


def test_complete_guards(db: Database, actor: str) -> None:
    _setup(db, actor)
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=2,
        fault_description="split",
        raised_on=date(2026, 1, 6),
    )
    with pytest.raises(StateError):
        complete_repair_order(db, actor=actor, repair_order_id=int(order["id"]))
    start_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), started_on=date(2026, 1, 7)
    )
    await_parts(db, actor=actor, repair_order_id=int(order["id"]))
    with pytest.raises(StateError):
        complete_repair_order(db, actor=actor, repair_order_id=int(order["id"]))
    from standfast.workshop import resume_repair_order

    resume_repair_order(db, actor=actor, repair_order_id=int(order["id"]))
    with pytest.raises(ValidationError):
        complete_repair_order(
            db, actor=actor, repair_order_id=int(order["id"]), completed_on=date(2026, 1, 5)
        )


def test_scrap_writes_off_owned_and_damaged(db: Database, actor: str) -> None:
    from standfast.workshop_completion import scrap_repair_order

    _setup(db, actor)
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
    order_id = _started(db, actor, quantity=4)
    finished = scrap_repair_order(
        db,
        actor=actor,
        repair_order_id=order_id,
        reason="split through the grain",
        completed_on=date(2026, 1, 9),
        labour_minutes=15,
    )
    assert finished["status"] == "scrapped"
    assert finished["outcome"] == "scrapped"
    assert finished["scrap_reason"] == "split through the grain"
    component = get_component(db, "BOARD-225")
    assert component["stock_total"] == 46
    assert component["stock_damaged"] == 6
    assert component["available"] == 40  # unchanged: scrapped units were unavailable
    rows = {(r["sku"], r["condition_pool"]): r for r in reconciliation_report(db)}
    assert rows[("BOARD-225", "damaged")]["located"] == 6
    assert rows[("BOARD-225", "damaged")]["unlocated"] == 0
    with pytest.raises(StateError):
        scrap_repair_order(db, actor=actor, repair_order_id=order_id, reason="again")


def test_scrap_from_queue_and_reason_required(db: Database, actor: str) -> None:
    from standfast.workshop_completion import scrap_repair_order

    _setup(db, actor)
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=3,
        fault_description="condemned on inspection",
        raised_on=date(2026, 1, 6),
    )
    with pytest.raises(ValidationError):
        scrap_repair_order(db, actor=actor, repair_order_id=int(order["id"]), reason=" ")
    finished = scrap_repair_order(
        db,
        actor=actor,
        repair_order_id=int(order["id"]),
        reason="condemned",
        completed_on=date(2026, 1, 6),
    )
    assert finished["status"] == "scrapped"
    assert get_component(db, "BOARD-225")["stock_total"] == 47
