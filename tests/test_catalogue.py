from __future__ import annotations

import pytest

from standfast.catalogue import (
    adjust_stock,
    create_component,
    create_customer,
    create_site,
    get_component,
    list_components,
    list_customers,
    repair_stock,
    set_component_status,
    set_customer_status,
    update_component,
    update_customer,
)
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database


def test_create_and_list_customer(db: Database, actor: str) -> None:
    customer = create_customer(
        db, actor=actor, name="Acme Builders", email="ops@acme.example", credit_limit_cents=500000
    )
    assert customer["id"] == 1
    assert customer["status"] == "active"
    assert [c["name"] for c in list_customers(db)] == ["Acme Builders"]
    assert list_customers(db, status="closed") == []


def test_customer_email_and_actor_are_validated(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as raised:
        create_customer(db, actor=actor, name="Acme", email="not-an-email")
    assert raised.value.code == "email_invalid"
    with pytest.raises(ValidationError) as raised:
        create_customer(db, actor="", name="Acme")
    assert raised.value.code == "actor_required"


def test_customer_status_transitions(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    updated = set_customer_status(db, actor=actor, customer_id=customer["id"], status="on_hold")
    assert updated["status"] == "on_hold"
    with pytest.raises(NotFoundError):
        set_customer_status(db, actor=actor, customer_id=999, status="active")
    with pytest.raises(ValidationError):
        set_customer_status(db, actor=actor, customer_id=customer["id"], status="vip")


def test_site_requires_real_customer(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        create_site(db, actor=actor, customer_id=42, name="North plot")
    customer = create_customer(db, actor=actor, name="Acme")
    site = create_site(db, actor=actor, customer_id=customer["id"], name="North plot")
    assert site["customer_id"] == customer["id"]


def test_component_lifecycle_and_availability(db: Database, actor: str) -> None:
    component = create_component(
        db,
        actor=actor,
        sku="tube-48-3m",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=500,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    assert component["sku"] == "TUBE-48-3M"
    assert component["available"] == 500
    assert component["committed"] == 0
    with pytest.raises(ConflictError) as raised:
        create_component(db, actor=actor, sku="TUBE-48-3M", name="Dupe", category="tube")
    assert raised.value.code == "sku_exists"
    with pytest.raises(ValidationError):
        create_component(db, actor=actor, sku="X-1", name="X", category="spaceship")
    assert [c["sku"] for c in list_components(db, category="tube")] == ["TUBE-48-3M"]
    assert get_component(db, "TUBE-48-3M")["available"] == 500
    with pytest.raises(NotFoundError):
        get_component(db, "NOPE-1")


def test_adjust_and_repair_stock(db: Database, actor: str) -> None:
    create_component(
        db, actor=actor, sku="BD-13", name="Board 1.3 m", category="board", stock_total=100
    )
    assert (
        adjust_stock(db, actor=actor, sku="BD-13", delta=50, reason="delivery")["available"] == 150
    )
    assert (
        adjust_stock(db, actor=actor, sku="BD-13", delta=-20, reason="scrapped")["available"] == 130
    )
    with pytest.raises(ValidationError):
        adjust_stock(db, actor=actor, sku="BD-13", delta=0, reason="nothing")
    with pytest.raises(ConflictError) as raised:
        repair_stock(db, actor=actor, sku="BD-13", quantity=1)
    assert raised.value.code == "repair_exceeds_damaged"


def test_update_customer_fields_clear_and_audit(db, actor) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="ops@acme.example", phone="0100")
    updated = update_customer(
        db,
        actor=actor,
        customer_id=customer["id"],
        name="Acme Ltd",
        email="",
        credit_limit_cents=1000_00,
        payment_terms_days=14,
    )
    assert updated["name"] == "Acme Ltd"
    assert updated["email"] is None
    assert updated["phone"] == "0100"
    assert updated["credit_limit_cents"] == 1000_00
    assert updated["payment_terms_days"] == 14


def test_update_customer_refusals(db, actor) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    with pytest.raises(ValidationError) as raised:
        update_customer(db, actor=actor, customer_id=customer["id"])
    assert raised.value.code == "customer_update_empty"
    with pytest.raises(ValidationError) as raised:
        update_customer(db, actor=actor, customer_id=customer["id"], email="not-an-email")
    assert raised.value.code == "email_invalid"
    with pytest.raises(NotFoundError):
        update_customer(db, actor=actor, customer_id=999, name="Ghost")


def test_update_component_and_status(db, actor) -> None:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=10)
    updated = update_component(
        db,
        actor=actor,
        sku="tube-48",
        name="Steel tube 3m",
        weekly_hire_rate_cents=95,
        description="",
    )
    assert updated["name"] == "Steel tube 3m"
    assert updated["weekly_hire_rate_cents"] == 95
    assert updated["stock_total"] == 10
    retired = set_component_status(db, actor=actor, sku="TUBE-48", status="retired")
    assert retired["status"] == "retired"
    assert (
        set_component_status(db, actor=actor, sku="TUBE-48", status="active")["status"] == "active"
    )
    with pytest.raises(ValidationError) as raised:
        update_component(db, actor=actor, sku="TUBE-48")
    assert raised.value.code == "component_update_empty"
    with pytest.raises(ValidationError):
        update_component(db, actor=actor, sku="TUBE-48", category="scaffold")
    with pytest.raises(NotFoundError):
        set_component_status(db, actor=actor, sku="NOPE-1", status="retired")
