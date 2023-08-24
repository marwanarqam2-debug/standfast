"""Hire-purchase drafts: lines, totals, schedule preview."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.hire_purchase import (
    add_line,
    create_agreement,
    get_agreement,
    list_agreements,
    remove_line,
)
from standfast.store import Database


def seed(db: Database) -> int:
    customer = create_customer(db, actor="sam", name="Acme Builders")
    create_component(
        db,
        actor="sam",
        sku="TUBE-48",
        name="Steel tube",
        category="tube",
        stock_total=100,
        replacement_cost_cents=1800,
    )
    create_component(
        db,
        actor="sam",
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=50,
        replacement_cost_cents=2400,
    )
    return int(customer["id"])


def draft(db: Database, customer_id: int) -> dict[str, object]:
    return create_agreement(
        db,
        actor="sam",
        customer_id=customer_id,
        start_on=date(2026, 1, 15),
        term_months=12,
        lines=[("TUBE-48", 50, None), ("BOARD-225", 10, 2000)],
        deposit_cents=10_000,
        interest_rate_bp=1200,
    )


def test_create_draft_totals_and_schedule(db: Database) -> None:
    agreement = draft(db, seed(db))
    assert agreement["reference"] == "HP-000001"
    assert agreement["status"] == "draft"
    assert agreement["cash_price_cents"] == 50 * 1800 + 10 * 2000
    assert agreement["financed_cents"] == 110_000 - 10_000
    schedule = agreement["schedule"]
    assert isinstance(schedule, list) and len(schedule) == 12
    assert sum(row["principal_cents"] for row in schedule) == 100_000
    assert agreement["total_payable_cents"] == 100_000 + agreement["total_interest_cents"]
    assert agreement["arrears_cents"] == 0  # draft owes nothing yet


def test_add_and_remove_line_recomputes(db: Database) -> None:
    customer_id = seed(db)
    agreement = create_agreement(
        db,
        actor="sam",
        customer_id=customer_id,
        start_on=date(2026, 1, 15),
        term_months=6,
        lines=[("TUBE-48", 10, None)],
    )
    assert agreement["cash_price_cents"] == 18_000
    agreement = add_line(
        db, actor="sam", agreement_id=int(agreement["id"]), sku="BOARD-225", quantity=5
    )
    assert agreement["cash_price_cents"] == 18_000 + 12_000
    agreement = remove_line(db, actor="sam", agreement_id=int(agreement["id"]), sku="BOARD-225")
    assert agreement["cash_price_cents"] == 18_000
    with pytest.raises(ValidationError):
        remove_line(db, actor="sam", agreement_id=int(agreement["id"]), sku="TUBE-48")


def test_create_refusals(db: Database) -> None:
    customer_id = seed(db)
    with pytest.raises(ValidationError):
        create_agreement(
            db,
            actor="sam",
            customer_id=customer_id,
            start_on=date(2026, 1, 15),
            term_months=12,
            lines=[],
        )
    with pytest.raises(ValidationError):  # deposit exceeds cash price
        create_agreement(
            db,
            actor="sam",
            customer_id=customer_id,
            start_on=date(2026, 1, 15),
            term_months=12,
            lines=[("TUBE-48", 1, None)],
            deposit_cents=999_999,
        )
    with pytest.raises(ConflictError):  # duplicate line
        create_agreement(
            db,
            actor="sam",
            customer_id=customer_id,
            start_on=date(2026, 1, 15),
            term_months=12,
            lines=[("TUBE-48", 1, None), ("TUBE-48", 2, None)],
        )
    with pytest.raises(NotFoundError):
        create_agreement(
            db,
            actor="sam",
            customer_id=999,
            start_on=date(2026, 1, 15),
            term_months=12,
            lines=[("TUBE-48", 1, None)],
        )
    with pytest.raises(NotFoundError):
        get_agreement(db, 999)


def test_list_filters(db: Database) -> None:
    customer_id = seed(db)
    draft(db, customer_id)
    assert len(list_agreements(db)) == 1
    assert len(list_agreements(db, status="draft")) == 1
    assert list_agreements(db, status="active") == []
    with pytest.raises(ValidationError):
        list_agreements(db, status="bogus")
