"""Workshop reports: queue order, turnaround and repair vs replacement."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component
from standfast.store import Database
from standfast.workshop import (
    await_parts,
    raise_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order
from standfast.workshop_reports import repair_queue


def _setup(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=100,
        replacement_cost_cents=2400,
    )
    create_component(
        db,
        actor=actor,
        sku="PIN-01",
        name="End pin",
        category="fitting",
        stock_total=50,
        replacement_cost_cents=150,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 40 WHERE sku = 'BOARD-225'")


def _raise(db: Database, actor: str, quantity: int, priority: str, raised: date) -> int:
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=quantity,
        fault_description="split",
        priority=priority,
        raised_on=raised,
        labour_rate_cents_per_hour=4500,
    )
    return int(order["id"])


def test_queue_orders_by_priority_then_age(db: Database, actor: str) -> None:
    _setup(db, actor)
    _raise(db, actor, 2, "normal", date(2026, 1, 5))
    _raise(db, actor, 2, "urgent", date(2026, 1, 8))
    _raise(db, actor, 2, "high", date(2026, 1, 6))
    _raise(db, actor, 2, "normal", date(2026, 1, 3))
    _raise(db, actor, 2, "low", date(2026, 1, 2))
    done = _raise(db, actor, 2, "urgent", date(2026, 1, 2))
    start_repair_order(db, actor=actor, repair_order_id=done, started_on=date(2026, 1, 3))
    complete_repair_order(db, actor=actor, repair_order_id=done, completed_on=date(2026, 1, 4))
    queue = repair_queue(db, as_of=date(2026, 1, 10))
    assert [row["priority"] for row in queue] == ["urgent", "high", "normal", "normal", "low"]
    assert [row["raised_on"] for row in queue] == [
        "2026-01-08",
        "2026-01-06",
        "2026-01-03",
        "2026-01-05",
        "2026-01-02",
    ]
    assert queue[0]["age_days"] == 2
    assert queue[-1]["age_days"] == 8
    # Awaiting parts stays in the queue.
    start_repair_order(
        db, actor=actor, repair_order_id=int(queue[0]["id"]), started_on=date(2026, 1, 9)
    )
    await_parts(db, actor=actor, repair_order_id=int(queue[0]["id"]))
    assert repair_queue(db, as_of=date(2026, 1, 10))[0]["status"] == "awaiting_parts"
