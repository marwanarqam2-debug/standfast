from __future__ import annotations

from datetime import date

import pytest

from standfast.call_offs import (
    cancel_call_off,
    create_call_off,
    fulfil_call_off,
    get_call_off,
    list_call_offs,
    place_call_off,
)
from standfast.catalogue import create_component, create_customer
from standfast.contracts import activate_contract, create_contract
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.store import Database


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=200,
        replacement_cost_cents=1000,
    )
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    activate_contract(db, actor=actor, contract_id=int(contract["id"]))
    return int(contract["id"])


def test_call_off_lifecycle_to_hire(db: Database, actor: str) -> None:
    contract_id = seed(db, actor)
    order = create_call_off(
        db,
        actor=actor,
        contract_id=contract_id,
        required_from=date(2026, 3, 2),
        required_to=date(2026, 3, 16),
        lines=[("TUBE-1", 25)],
    )
    assert order["reference"] == "CO-000001"
    assert order["status"] == "draft"
    with pytest.raises(StateError):
        fulfil_call_off(db, actor=actor, order_id=int(order["id"]))
    place_call_off(db, actor=actor, order_id=int(order["id"]))
    fulfilled = fulfil_call_off(db, actor=actor, order_id=int(order["id"]))
    assert fulfilled["status"] == "fulfilled"
    assert fulfilled["hire"]["contract_id"] == contract_id
    assert fulfilled["hire"]["lines"][0]["quantity"] == 25
    assert fulfilled["hire"]["status"] == "draft"
    with pytest.raises(StateError):
        fulfil_call_off(db, actor=actor, order_id=int(order["id"]))
    assert [row["id"] for row in list_call_offs(db, status="fulfilled")] == [order["id"]]


def test_call_off_validation_and_cancel(db: Database, actor: str) -> None:
    contract_id = seed(db, actor)
    with pytest.raises(ValidationError):
        create_call_off(
            db,
            actor=actor,
            contract_id=contract_id,
            required_from=date(2026, 3, 2),
            required_to=date(2026, 3, 16),
            lines=[],
        )
    with pytest.raises(ValidationError):
        create_call_off(
            db,
            actor=actor,
            contract_id=contract_id,
            required_from=date(2026, 3, 2),
            required_to=date(2026, 3, 16),
            lines=[("TUBE-1", 1), ("TUBE-1", 2)],
        )
    with pytest.raises(NotFoundError):
        create_call_off(
            db,
            actor=actor,
            contract_id=contract_id,
            required_from=date(2026, 3, 2),
            required_to=date(2026, 3, 16),
            lines=[("NOPE-1", 1)],
        )
    order = create_call_off(
        db,
        actor=actor,
        contract_id=contract_id,
        required_from=date(2027, 3, 2),
        required_to=date(2027, 3, 16),
        lines=[("TUBE-1", 5)],
    )
    with pytest.raises(StateError):  # required period outside contract term
        place_call_off(db, actor=actor, order_id=int(order["id"]))
    cancelled = cancel_call_off(
        db, actor=actor, order_id=int(order["id"]), reason="project shelved"
    )
    assert cancelled["status"] == "cancelled"
    assert get_call_off(db, int(order["id"]))["cancel_reason"] == "project shelved"


def test_call_off_line_amendment(db: Database, actor: str) -> None:
    from standfast.call_offs import add_call_off_line, remove_call_off_line
    from standfast.catalogue import create_component

    contract_id = seed(db, actor)
    create_component(
        db,
        actor=actor,
        sku="BD-13",
        name="Board",
        category="board",
        stock_total=50,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=500,
    )
    order = create_call_off(
        db,
        actor=actor,
        contract_id=contract_id,
        required_from=date(2026, 3, 2),
        required_to=date(2026, 3, 16),
        lines=[("TUBE-1", 10)],
    )
    with pytest.raises(StateError):  # last line cannot be removed
        remove_call_off_line(db, actor=actor, order_id=int(order["id"]), sku="TUBE-1")
    updated = add_call_off_line(db, actor=actor, order_id=int(order["id"]), sku="BD-13", quantity=5)
    assert len(updated["lines"]) == 2
    updated = add_call_off_line(
        db, actor=actor, order_id=int(order["id"]), sku="TUBE-1", quantity=5
    )
    tube = next(line for line in updated["lines"] if line["sku"] == "TUBE-1")
    assert tube["quantity"] == 15
    updated = remove_call_off_line(db, actor=actor, order_id=int(order["id"]), sku="BD-13")
    assert len(updated["lines"]) == 1
    place_call_off(db, actor=actor, order_id=int(order["id"]))
    with pytest.raises(StateError):  # placed: locked
        add_call_off_line(db, actor=actor, order_id=int(order["id"]), sku="BD-13", quantity=1)
