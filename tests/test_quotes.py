"""Quotes: creation, pricing, lifecycle, expiry and conversion."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.quotes import add_quote_line, create_quote, get_quote, list_quotes
from standfast.store import Database

VALID_UNTIL = date(2026, 2, 1)
START = date(2026, 2, 2)
END = date(2026, 2, 16)  # exactly two hire weeks


@pytest.fixture
def customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme Builders")["id"])


@pytest.fixture
def component(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board 225 mm",
        category="board",
        stock_total=500,
        weekly_hire_rate_cents=120,
        replacement_cost_cents=2500,
        weight_grams=12000,
    )


def make_quote(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "customer_id": customer_id,
        "valid_until": VALID_UNTIL,
        "hire_start_date": START,
        "hire_end_date": END,
    }
    kwargs.update(overrides)
    return create_quote(db, **kwargs)


def test_create_quote_reference_weeks_and_totals(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, deposit_cents=50000, tax_rate_basis_points=2000)
    assert quote["reference"] == "Q-000001"
    assert quote["status"] == "draft"
    assert quote["hire_weeks"] == 2
    assert quote["lines"] == []
    assert quote["subtotal_cents"] == 0
    assert quote["total_due_cents"] == 50000  # deposit on top of a zero total
    assert quote["customer_name"] == "Acme Builders"
    assert quote["design"] is None


def test_create_quote_one_week_minimum(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, hire_end_date=date(2026, 2, 4))
    assert quote["hire_weeks"] == 1


def test_create_quote_unknown_customer_and_site_mismatch(
    db: Database, actor: str, customer: int
) -> None:
    with pytest.raises(NotFoundError) as raised:
        make_quote(db, actor, 999)
    assert raised.value.code == "customer_not_found"
    other = int(create_customer(db, actor=actor, name="Other Ltd")["id"])
    site = create_site(db, actor=actor, customer_id=other, name="Depot")
    with pytest.raises(ValidationError) as raised:
        make_quote(db, actor, customer, site_id=int(site["id"]))
    assert raised.value.code == "site_customer_mismatch"


def test_create_quote_closed_customer_refused(db: Database, actor: str, customer: int) -> None:
    from standfast.catalogue import set_customer_status

    set_customer_status(db, actor=actor, customer_id=customer, status="closed")
    with pytest.raises(ConflictError) as raised:
        make_quote(db, actor, customer)
    assert raised.value.code == "customer_closed"


def test_get_and_list_quotes(db: Database, actor: str, customer: int) -> None:
    make_quote(db, actor, customer)
    make_quote(db, actor, customer, notes="Second")
    assert get_quote(db, 2)["notes"] == "Second"
    listed = list_quotes(db, customer_id=customer)
    assert [row["reference"] for row in listed] == ["Q-000001", "Q-000002"]
    assert listed[0]["line_count"] == 0
    assert list_quotes(db, status="sent") == []
    with pytest.raises(ValidationError):
        list_quotes(db, status="pending")
    with pytest.raises(NotFoundError) as raised:
        get_quote(db, 999)
    assert raised.value.code == "quote_not_found"


def test_add_component_line_defaults_rate_and_weeks(
    db: Database, actor: str, customer: int, component: None
) -> None:
    quote = make_quote(db, actor, customer)
    updated = add_quote_line(
        db, actor=actor, quote_id=int(quote["id"]), sku="board-225", quantity=90
    )
    line = updated["lines"][0]
    assert line["sku"] == "BOARD-225"
    assert line["description"] == "Scaffold board 225 mm"
    assert line["weekly_rate_cents"] == 120  # catalogue rate, snapshotted
    assert line["weeks"] == 2  # the quote's hire period
    assert line["amount_cents"] == 90 * 2 * 120
    assert updated["subtotal_cents"] == 21600
    assert updated["total_cents"] == 21600  # no tax configured


def test_add_manual_labour_and_transport_lines(db: Database, actor: str, customer: int) -> None:
    quote = make_quote(db, actor, customer, deposit_cents=10000, tax_rate_basis_points=2000)
    quote_id = int(quote["id"])
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="erection",
        description="Erect scaffold, 2 crew",
        quantity=1,
        weekly_rate_cents=80000,
    )
    add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="transport",
        description="Delivery and collection",
        quantity=2,
        weekly_rate_cents=15000,
    )
    updated = add_quote_line(
        db,
        actor=actor,
        quote_id=quote_id,
        kind="dismantle",
        description="Dismantle scaffold",
        quantity=1,
        weekly_rate_cents=48000,
    )
    # One-off lines price at weeks=1: 80000 + 2*15000 + 48000.
    assert updated["subtotal_cents"] == 158000
    assert updated["tax_cents"] == 31600  # 20% on the subtotal
    assert updated["total_cents"] == 189600
    assert updated["total_due_cents"] == 199600  # plus deposit held
    assert all(line["weeks"] == 1 for line in updated["lines"])
    assert all(line["component_id"] is None for line in updated["lines"])
