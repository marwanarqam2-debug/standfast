from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hire_variations import (
    early_offhire_credit,
    extend_hire,
    variation_history,
    vary_line_quantity,
)
from standfast.hires import add_line, create_hire, dispatch_hire, get_hire, reserve_hire
from standfast.store import Database


def seed(db: Database, actor: str, *, credit_limit_cents: int = 0) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=credit_limit_cents)
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=50,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    return int(hire["id"])


def test_extend_hire_and_refusals(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    updated = extend_hire(
        db,
        actor=actor,
        hire_id=hire_id,
        new_expected_end=date(2026, 2, 2),
        reason="weather delay",
    )
    assert updated["expected_end_date"] == "2026-02-02"
    with pytest.raises(ValidationError):
        extend_hire(
            db,
            actor=actor,
            hire_id=hire_id,
            new_expected_end=date(2026, 2, 2),
            reason="same",
        )
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    extend_hire(db, actor=actor, hire_id=hire_id, new_expected_end=date(2026, 2, 9), reason="more")
    history = variation_history(db, hire_id=hire_id)
    assert [h["action"] for h in history].count("hire.extend") == 2


def test_extend_credit_recheck(db: Database, actor: str) -> None:
    # 10 units x 1000c x 2 weeks = 20000 fits 25000; 4 weeks = 40000 does not.
    hire_id = seed(db, actor, credit_limit_cents=25000)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(ConflictError):
        extend_hire(
            db,
            actor=actor,
            hire_id=hire_id,
            new_expected_end=date(2026, 2, 2),
            reason="longer",
        )
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-01-19"


def test_vary_line_quantity_reserved(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    updated = vary_line_quantity(
        db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=20, reason="extra lift"
    )
    assert updated["lines"][0]["quantity"] == 20
    with pytest.raises(ConflictError):  # only 30 left available
        vary_line_quantity(
            db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=60, reason="too many"
        )
    updated = vary_line_quantity(
        db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=0, reason="not needed"
    )
    assert updated["lines"] == []
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError):
        vary_line_quantity(
            db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=1, reason="late"
        )


def test_early_offhire_credit(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    # Expected 2 weeks; finish after 1 week saves 1 x 10 x 1000.
    credit = early_offhire_credit(db, hire_id=hire_id, actual_end=date(2026, 1, 12))
    assert credit["weeks_saved"] == 1
    assert credit["credit_cents"] == 10000
    # Inside week 2 still bills 2 weeks: no credit.
    credit = early_offhire_credit(db, hire_id=hire_id, actual_end=date(2026, 1, 13))
    assert credit["credit_cents"] == 0
    # Overrun credits nothing.
    credit = early_offhire_credit(db, hire_id=hire_id, actual_end=date(2026, 2, 1))
    assert credit["weeks_saved"] == 0
    with pytest.raises(ValidationError):
        early_offhire_credit(db, hire_id=hire_id, actual_end=date(2026, 1, 1))


def test_remove_line_on_reserved_frees_stock(db: Database, actor: str) -> None:
    from standfast.catalogue import get_component
    from standfast.hires import remove_line

    hire_id = seed(db, actor)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    assert get_component(db, "TUBE-48")["available"] == 40
    remove_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48")
    assert get_component(db, "TUBE-48")["available"] == 50


def test_add_line_rate_conflict_refused(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    with pytest.raises(ConflictError):
        add_line(
            db,
            actor=actor,
            hire_id=hire_id,
            sku="TUBE-48",
            quantity=1,
            weekly_rate_cents=500,
        )
    # Same rate adds fine.
    line = add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=1)
    assert line["quantity"] == 11
