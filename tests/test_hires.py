from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, get_component
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_returns import return_items
from standfast.hires import (
    add_line,
    cancel_hire,
    close_hire,
    create_hire,
    dispatch_hire,
    get_hire,
    list_hires,
    overdue_hires,
    remove_line,
    reserve_hire,
)
from standfast.store import Database

START = date(2026, 1, 5)
END = date(2026, 1, 19)


@pytest.fixture
def yard(db: Database, actor: str) -> tuple[Database, int]:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    create_component(
        db,
        actor=actor,
        sku="BD-13",
        name="Board 1.3 m",
        category="board",
        stock_total=40,
        weekly_hire_rate_cents=120,
        replacement_cost_cents=900,
    )
    return db, int(customer["id"])


def make_hire(db: Database, actor: str, customer_id: int, **kwargs) -> int:
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=START,
        expected_end_date=END,
        **kwargs,
    )
    return int(hire["id"])


def test_hire_reference_and_draft_state(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id, deposit_cents=50000)
    hire = get_hire(db, hire_id)
    assert hire["reference"] == "SF-000001"
    assert hire["status"] == "draft"
    assert hire["customer_name"] == "Acme Builders"
    assert hire["lines"] == []


def test_create_hire_validates_customer_and_dates(yard, actor: str) -> None:
    db, customer_id = yard
    with pytest.raises(NotFoundError):
        create_hire(db, actor=actor, customer_id=999, start_date=START, expected_end_date=END)
    with pytest.raises(ValidationError):
        create_hire(
            db, actor=actor, customer_id=customer_id, start_date=END, expected_end_date=START
        )


def test_reserve_commits_stock_and_blocks_overcommit(yard, actor: str) -> None:
    db, customer_id = yard
    first = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=first, sku="TUBE-48-3M", quantity=80)
    reserve_hire(db, actor=actor, hire_id=first)
    assert get_component(db, "TUBE-48-3M")["available"] == 20

    second = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=second, sku="TUBE-48-3M", quantity=30)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=second)
    assert raised.value.code == "insufficient_stock"
    assert get_hire(db, second)["status"] == "draft"  # failed reserve changed nothing


def test_add_line_to_reserved_hire_checks_availability(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=40)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(ConflictError):
        add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=1)


def test_reserve_empty_hire_refused(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    with pytest.raises(ValidationError) as raised:
        reserve_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.code == "hire_no_lines"


def test_full_lifecycle_with_damage_and_loss(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id, deposit_cents=50000)
    add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48-3M", quantity=10)
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=5)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)

    partial = return_items(
        db, actor=actor, hire_id=hire_id, sku="TUBE-48-3M", returned=7, damaged=2, lost=1
    )
    assert partial["outstanding"] == 0
    assert partial["charges_cents"] == 3 * 1800
    assert partial["hire_status"] == "on_hire"  # boards still out
    component = get_component(db, "TUBE-48-3M")
    assert component["stock_damaged"] == 2
    assert component["stock_lost"] == 1
    assert component["available"] == 97

    final = return_items(
        db, actor=actor, hire_id=hire_id, sku="BD-13", returned=5, return_date=date(2026, 1, 18)
    )
    assert final["hire_status"] == "off_hired"
    hire = get_hire(db, hire_id)
    assert hire["status"] == "off_hired"
    assert hire["actual_end_date"] == "2026-01-18"
    assert close_hire(db, actor=actor, hire_id=hire_id)["status"] == "closed"


def test_return_cannot_exceed_outstanding(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=5)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(ConflictError) as raised:
        return_items(db, actor=actor, hire_id=hire_id, sku="BD-13", returned=6)
    assert raised.value.code == "return_exceeds_outstanding"
    with pytest.raises(ValidationError):
        return_items(db, actor=actor, hire_id=hire_id, sku="BD-13")


def test_illegal_transitions_are_state_errors(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    with pytest.raises(StateError) as raised:
        dispatch_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.exit_code == 1
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=5)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError):
        cancel_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError):
        remove_line(db, actor=actor, hire_id=hire_id, sku="BD-13")


def test_cancel_reserved_hire_releases_stock(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48-3M", quantity=100)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    assert get_component(db, "TUBE-48-3M")["available"] == 0
    cancel_hire(db, actor=actor, hire_id=hire_id)
    assert get_component(db, "TUBE-48-3M")["available"] == 100


def test_overdue_and_listing(yard, actor: str) -> None:
    db, customer_id = yard
    hire_id = make_hire(db, actor, customer_id)
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=5)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    assert overdue_hires(db, as_of=END) == []
    overdue = overdue_hires(db, as_of=date(2026, 1, 25))
    assert len(overdue) == 1
    assert overdue[0]["days_overdue"] == 6
    assert [h["id"] for h in list_hires(db, status="on_hire")] == [hire_id]
    assert list_hires(db, customer_id=999) == []
