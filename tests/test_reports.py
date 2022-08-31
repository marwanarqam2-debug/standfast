from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.core import (
    audit_trail,
    customer_exposure,
    hire_summary,
    low_stock,
    stock_report,
)
from standfast.catalogue import create_component, create_customer, create_site
from standfast.errors import ConflictError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, remove_line, reserve_hire
from standfast.store import Database


@pytest.fixture
def yard(db: Database, actor: str) -> tuple[Database, int]:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=100000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
    )
    create_component(
        db,
        actor=actor,
        sku="BD-1",
        name="Board",
        category="board",
        stock_total=2,
        weekly_hire_rate_cents=100,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 12),
        deposit_cents=20000,
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    return db, int(customer["id"])


def test_stock_and_low_stock_reports(yard) -> None:
    db, _ = yard
    rows = {row["sku"]: row for row in stock_report(db)}
    assert rows["TUBE-1"]["available"] == 0
    assert rows["BD-1"]["available"] == 2
    assert [row["sku"] for row in low_stock(db, threshold=0)] == ["TUBE-1"]
    assert {row["sku"] for row in low_stock(db, threshold=2)} == {"TUBE-1", "BD-1"}


def test_hire_summary_and_exposure(yard) -> None:
    db, customer_id = yard
    summary = hire_summary(db)
    assert summary["hires_by_status"] == {"on_hire": 1}
    assert summary["units_on_hire"] == 10
    exposure = customer_exposure(db)
    assert exposure[0]["customer_id"] == customer_id
    assert exposure[0]["live_hires"] == 1
    assert exposure[0]["deposits_held_cents"] == 20000


def test_audit_trail_filters_and_limit(yard) -> None:
    db, _ = yard
    rows = audit_trail(db, entity_type="hire", limit=3)
    assert len(rows) == 3
    assert all(row["entity_type"] == "hire" for row in rows)
    assert isinstance(rows[0]["detail"], dict)
    with pytest.raises(ValidationError):
        audit_trail(db, limit=0)


def test_credit_limit_blocks_reservation(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Small Credit", credit_limit_cents=500)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=100,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=10)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    assert raised.value.code == "credit_limit_exceeded"


def test_site_customer_mismatch_and_remove_line(db: Database, actor: str) -> None:
    first = create_customer(db, actor=actor, name="First")
    second = create_customer(db, actor=actor, name="Second")
    site = create_site(db, actor=actor, customer_id=int(first["id"]), name="Plot A")
    with pytest.raises(ValidationError) as raised:
        create_hire(
            db,
            actor=actor,
            customer_id=int(second["id"]),
            site_id=int(site["id"]),
            start_date=date(2026, 1, 5),
            expected_end_date=date(2026, 1, 12),
        )
    assert raised.value.code == "site_customer_mismatch"

    create_component(db, actor=actor, sku="BD-1", name="Board", category="board", stock_total=5)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(first["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 12),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BD-1", quantity=5)
    remove_line(db, actor=actor, hire_id=int(hire["id"]), sku="BD-1")
    with pytest.raises(ValidationError) as raised:
        reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    assert raised.value.code == "hire_no_lines"
