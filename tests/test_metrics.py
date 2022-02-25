"""Operational metrics derived from a seeded yard."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.metrics import collect_metrics
from standfast.store import Database

AS_OF = date(2026, 1, 20)


def seed_yard(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=100,
        weekly_hire_rate_cents=120,
    )
    create_component(
        db,
        actor=actor,
        sku="COUPLER-RA",
        name="Right-angle coupler",
        category="coupler",
        stock_total=50,
        weekly_hire_rate_cents=30,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="BOARD-225", quantity=40)
    add_line(db, actor=actor, hire_id=hire_id, sku="COUPLER-RA", quantity=50)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    return hire_id


def test_metrics_empty_yard(db: Database) -> None:
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["as_of"] == "2026-01-20"
    assert metrics["hires"]["total"] == 0
    assert metrics["stock"]["utilisation_percent"] is None
    assert metrics["customers"]["total"] == 0


def test_metrics_hires_and_stock(db: Database, actor: str) -> None:
    seed_yard(db, actor)
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["hires"]["by_status"]["on_hire"] == 1
    assert metrics["hires"]["units_out"] == 90
    assert metrics["hires"]["units_committed"] == 90
    assert metrics["hires"]["overdue"] == 1  # expected back 2026-01-19
    stock = metrics["stock"]
    assert stock["stock_total"] == 150
    assert stock["committed"] == 90
    assert stock["available"] == 60
    assert stock["utilisation_percent"] == 60.0
    assert stock["out_of_stock_lines"] == 1  # couplers fully committed
    assert metrics["customers"]["by_status"]["active"] == 1
