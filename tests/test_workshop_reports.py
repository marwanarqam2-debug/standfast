"""Workshop reports: queue order, turnaround and repair vs replacement."""

from __future__ import annotations

from datetime import date

from standfast.analytics.workshop import repair_queue
from standfast.catalogue import create_component
from standfast.store import Database
from standfast.workshop import (
    await_parts,
    raise_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order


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


def test_turnaround_report(db: Database, actor: str) -> None:
    from standfast.analytics.workshop import turnaround_report
    from standfast.workshop_completion import scrap_repair_order

    _setup(db, actor)
    # Repaired in 2, 4 and 9 days; scrapped in 1.
    for raised, completed in [
        (date(2026, 1, 5), date(2026, 1, 7)),
        (date(2026, 1, 5), date(2026, 1, 9)),
        (date(2026, 1, 5), date(2026, 1, 14)),
    ]:
        order_id = _raise(db, actor, 2, "normal", raised)
        start_repair_order(db, actor=actor, repair_order_id=order_id, started_on=raised)
        complete_repair_order(db, actor=actor, repair_order_id=order_id, completed_on=completed)
    scrap_id = _raise(db, actor, 3, "normal", date(2026, 1, 5))
    scrap_repair_order(
        db,
        actor=actor,
        repair_order_id=scrap_id,
        reason="condemned",
        completed_on=date(2026, 1, 6),
    )
    report = turnaround_report(db)
    assert report["repaired"]["orders"] == 3
    assert report["repaired"]["units"] == 6
    assert report["repaired"]["average_days"] == 5.0
    assert report["repaired"]["median_days"] == 4.0
    assert report["repaired"]["fastest_days"] == 2
    assert report["repaired"]["slowest_days"] == 9
    assert report["scrapped"]["orders"] == 1
    assert report["scrapped"]["average_days"] == 1.0
    assert {(row["sku"], row["outcome"]) for row in report["by_component"]} == {
        ("BOARD-225", "repaired"),
        ("BOARD-225", "scrapped"),
    }
    windowed = turnaround_report(db, date_from=date(2026, 1, 8), date_to=date(2026, 1, 31))
    assert windowed["repaired"]["orders"] == 2
    assert windowed["scrapped"]["orders"] == 0
    assert windowed["scrapped"]["average_days"] is None


def test_repair_vs_replacement(db: Database, actor: str) -> None:
    from standfast.analytics.workshop import repair_vs_replacement
    from standfast.workshop_costing import add_repair_part, log_labour

    _setup(db, actor)
    # Cheap repair: 5 boards, 1h labour (45.00) + 5 pins (7.50) = 52.50
    # against 5 x 24.00 = 120.00 replacement: 43.8% economic.
    cheap = _raise(db, actor, 5, "normal", date(2026, 1, 5))
    start_repair_order(db, actor=actor, repair_order_id=cheap, started_on=date(2026, 1, 6))
    log_labour(db, actor=actor, repair_order_id=cheap, minutes=60)
    add_repair_part(db, actor=actor, repair_order_id=cheap, sku="PIN-01", quantity=5)
    complete_repair_order(db, actor=actor, repair_order_id=cheap, completed_on=date(2026, 1, 7))
    # Dear repair: 2 boards, 2h labour = 90.00 against 48.00: exceeds.
    dear = _raise(db, actor, 2, "normal", date(2026, 1, 5))
    start_repair_order(db, actor=actor, repair_order_id=dear, started_on=date(2026, 1, 6))
    log_labour(db, actor=actor, repair_order_id=dear, minutes=120)
    # Marginal open order: 4 boards, 90 min = 67.50 against 96.00 = 70.3%
    # is economic; 100 min = 75.00 is 78.1% marginal.
    marginal = _raise(db, actor, 4, "normal", date(2026, 1, 5))
    start_repair_order(db, actor=actor, repair_order_id=marginal, started_on=date(2026, 1, 6))
    log_labour(db, actor=actor, repair_order_id=marginal, minutes=100)

    rows = repair_vs_replacement(db)
    assert [row["reference"] for row in rows] == ["RO-000002", "RO-000003", "RO-000001"]
    assert rows[0]["verdict"] == "exceeds_replacement"
    assert rows[0]["ratio_percent"] == 187.5
    assert rows[0]["cost_per_unit_cents"] == 4500
    assert rows[1]["verdict"] == "marginal"
    assert rows[1]["status"] == "in_progress"  # open orders included, cost so far
    assert rows[2]["verdict"] == "economic"
    assert rows[2]["total_cost_cents"] == 5250
    assert rows[2]["cost_per_unit_cents"] == 1050
    assert [row["reference"] for row in repair_vs_replacement(db, only_exceeds=True)] == [
        "RO-000002"
    ]
    finished = repair_vs_replacement(db, include_open=False)
    assert [row["reference"] for row in finished] == ["RO-000001"]


def test_repair_vs_replacement_unknown_without_replacement_cost(db: Database, actor: str) -> None:
    from standfast.analytics.workshop import repair_vs_replacement

    create_component(
        db, actor=actor, sku="ODD-1", name="Odd fitting", category="other", stock_total=5
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 2 WHERE sku = 'ODD-1'")
    raise_repair_order(db, actor=actor, sku="ODD-1", quantity=2, fault_description="bent")
    rows = repair_vs_replacement(db)
    assert rows[0]["verdict"] == "unknown"
    assert rows[0]["ratio_percent"] is None


def test_turnaround_window_validation(db: Database, actor: str) -> None:
    import pytest as _pytest

    from standfast.analytics.workshop import turnaround_report
    from standfast.errors import ValidationError

    with _pytest.raises(ValidationError):
        turnaround_report(db, date_from=date(2026, 2, 1), date_to=date(2026, 1, 1))
