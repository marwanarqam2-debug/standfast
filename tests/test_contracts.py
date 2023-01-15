from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.contracts import (
    activate_contract,
    create_contract,
    get_contract,
    list_contracts,
    remove_rebate_tier,
    require_live_contract,
    set_rebate_tier,
    terminate_contract,
)
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database

START = date(2026, 1, 1)
END = date(2026, 12, 31)


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    return int(customer["id"])


def make(db: Database, actor: str, customer_id: int, **kwargs) -> int:
    contract = create_contract(
        db,
        actor=actor,
        customer_id=customer_id,
        title="2026 framework",
        starts_on=START,
        ends_on=END,
        **kwargs,
    )
    return int(contract["id"])


def test_create_activate_expire_derive(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    contract_id = make(db, actor, customer_id, committed_min_spend_cents=100_000)
    contract = get_contract(db, contract_id, as_of=date(2026, 6, 1))
    assert contract["reference"] == "FC-000001"
    assert contract["derived_status"] == "draft"
    activate_contract(db, actor=actor, contract_id=contract_id)
    assert get_contract(db, contract_id, as_of=date(2026, 12, 31))["derived_status"] == "active"
    assert get_contract(db, contract_id, as_of=date(2027, 1, 1))["derived_status"] == "expired"
    assert [row["id"] for row in list_contracts(db, status="expired", as_of=date(2027, 1, 1))] == [
        contract_id
    ]
    with pytest.raises(StateError):
        activate_contract(db, actor=actor, contract_id=contract_id)


def test_create_validates(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        make(db, actor, 999)
    customer_id = seed(db, actor)
    with pytest.raises(ValidationError):
        create_contract(
            db,
            actor=actor,
            customer_id=customer_id,
            title="x",
            starts_on=END,
            ends_on=START,
        )
    with pytest.raises(NotFoundError):
        make(db, actor, customer_id, price_list_id=999)


def test_rebate_tiers_draft_only(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    contract_id = make(db, actor, customer_id)
    set_rebate_tier(
        db,
        actor=actor,
        contract_id=contract_id,
        threshold_cents=50_000,
        rebate_basis_points=200,
    )
    contract = set_rebate_tier(
        db,
        actor=actor,
        contract_id=contract_id,
        threshold_cents=50_000,
        rebate_basis_points=250,
    )
    assert contract["rebate_tiers"][0]["rebate_basis_points"] == 250
    with pytest.raises(ValidationError):
        set_rebate_tier(
            db,
            actor=actor,
            contract_id=contract_id,
            threshold_cents=1,
            rebate_basis_points=0,
        )
    remove_rebate_tier(db, actor=actor, contract_id=contract_id, threshold_cents=50_000)
    with pytest.raises(NotFoundError):
        remove_rebate_tier(db, actor=actor, contract_id=contract_id, threshold_cents=50_000)
    activate_contract(db, actor=actor, contract_id=contract_id)
    with pytest.raises(StateError):
        set_rebate_tier(
            db,
            actor=actor,
            contract_id=contract_id,
            threshold_cents=1,
            rebate_basis_points=100,
        )


def test_terminate_and_live_predicate(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    other = create_customer(db, actor=actor, name="Other")
    contract_id = make(db, actor, customer_id)
    with db.read() as conn, pytest.raises(StateError):  # still draft
        require_live_contract(
            conn, contract_id=contract_id, customer_id=customer_id, on_date=date(2026, 6, 1)
        )
    activate_contract(db, actor=actor, contract_id=contract_id)
    with db.read() as conn:
        row = require_live_contract(
            conn, contract_id=contract_id, customer_id=customer_id, on_date=date(2026, 6, 1)
        )
        assert row["reference"] == "FC-000001"
        with pytest.raises(ValidationError):
            require_live_contract(
                conn,
                contract_id=contract_id,
                customer_id=int(other["id"]),
                on_date=date(2026, 6, 1),
            )
        with pytest.raises(StateError):  # after term
            require_live_contract(
                conn, contract_id=contract_id, customer_id=customer_id, on_date=date(2027, 1, 1)
            )
        with pytest.raises(StateError):  # before term
            require_live_contract(
                conn, contract_id=contract_id, customer_id=customer_id, on_date=date(2025, 12, 31)
            )
    terminate_contract(db, actor=actor, contract_id=contract_id, reason="customer insolvency")
    with pytest.raises(StateError):
        terminate_contract(db, actor=actor, contract_id=contract_id, reason="again")


def test_closed_customer_refused(db: Database, actor: str) -> None:
    from standfast.catalogue import set_customer_status

    customer_id = seed(db, actor)
    set_customer_status(db, actor=actor, customer_id=customer_id, status="closed")
    with pytest.raises(ConflictError):
        make(db, actor, customer_id)


def test_renew_clones_terms_and_tiers(db: Database, actor: str) -> None:
    from standfast.contracts import renew_contract

    customer_id = seed(db, actor)
    contract_id = make(db, actor, customer_id, committed_min_spend_cents=50_000)
    set_rebate_tier(
        db, actor=actor, contract_id=contract_id, threshold_cents=10_000, rebate_basis_points=300
    )
    activate_contract(db, actor=actor, contract_id=contract_id)
    successor = renew_contract(
        db,
        actor=actor,
        contract_id=contract_id,
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    assert successor["status"] == "draft"
    assert successor["committed_min_spend_cents"] == 50_000
    assert successor["rebate_tiers"][0]["rebate_basis_points"] == 300
    assert "FC-000001" in successor["notes"]
