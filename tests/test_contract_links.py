from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.contracts import activate_contract, create_contract
from standfast.errors import StateError, ValidationError
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.hires import add_line, create_hire, get_hire, reserve_hire
from standfast.invoicing import create_invoice
from standfast.pricing import create_price_list, set_price_list_item, set_price_list_status
from standfast.quotes import add_quote_line, create_quote
from standfast.store import Database


def seed(db: Database, actor: str) -> tuple[int, int]:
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
    price_list = create_price_list(db, actor=actor, name="Framework card")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-1",
        weekly_rate_cents=150,
    )
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
        price_list_id=int(price_list["id"]),
    )
    return int(customer["id"]), int(contract["id"])


def test_hire_under_contract_uses_rate_card_and_invoice_snapshots(db: Database, actor: str) -> None:
    customer_id, contract_id = seed(db, actor)
    with pytest.raises(StateError):  # draft contract takes no business
        create_hire(
            db,
            actor=actor,
            customer_id=customer_id,
            start_date=date(2026, 2, 2),
            expected_end_date=date(2026, 2, 16),
            contract_id=contract_id,
        )
    activate_contract(db, actor=actor, contract_id=contract_id)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
        contract_id=contract_id,
    )
    line = add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=10)
    assert line["weekly_rate_cents"] == 150  # contract card, not standard 200
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=int(hire["id"]))
    assert invoice["contract_id"] == contract_id
    assert get_hire(db, int(hire["id"]))["contract_id"] == contract_id


def test_quote_under_contract_and_mismatch(db: Database, actor: str) -> None:
    customer_id, contract_id = seed(db, actor)
    activate_contract(db, actor=actor, contract_id=contract_id)
    quote = create_quote(
        db,
        actor=actor,
        customer_id=customer_id,
        valid_until=date(2026, 3, 1),
        hire_start_date=date(2026, 2, 2),
        hire_end_date=date(2026, 2, 16),
        contract_id=contract_id,
    )
    updated = add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="TUBE-1", quantity=10)
    assert updated["lines"][0]["weekly_rate_cents"] == 150
    other = create_customer(db, actor=actor, name="Other")
    with pytest.raises(ValidationError):
        create_invoice(db, actor=actor, customer_id=int(other["id"]), contract_id=contract_id)
    invoice = create_invoice(db, actor=actor, customer_id=customer_id, contract_id=contract_id)
    assert invoice["contract_id"] == contract_id
