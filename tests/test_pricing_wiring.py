from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.hires import add_line, create_hire, get_hire
from standfast.pricing import (
    create_price_list,
    set_customer_pricing,
    set_price_list_item,
    set_price_list_status,
)
from standfast.pricing_resolve import set_duration_discount
from standfast.quotes import add_quote_line, create_quote
from standfast.store import Database


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    price_list = create_price_list(db, actor=actor, name="Trade")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
    )
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    set_customer_pricing(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        discount_basis_points=1000,
        price_list_id=int(price_list["id"]),
    )
    set_duration_discount(db, actor=actor, min_weeks=4, discount_basis_points=500)
    return int(customer["id"])


def test_hire_line_snapshots_resolved_rate(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 16),  # 6 weeks
    )
    line = add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    # 800 list -> 720 after customer 10% -> 684 after duration 5%.
    assert line["weekly_rate_cents"] == 684
    # Later list edits do not reprice the snapshot.
    set_price_list_item(db, actor=actor, price_list_id=1, sku="TUBE-48", weekly_rate_cents=100)
    assert get_hire(db, int(hire["id"]))["lines"][0]["weekly_rate_cents"] == 684
    # Explicit rate wins and takes no discounts.
    hire2 = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 16),
    )
    line2 = add_line(
        db,
        actor=actor,
        hire_id=int(hire2["id"]),
        sku="TUBE-48",
        quantity=1,
        weekly_rate_cents=999,
    )
    assert line2["weekly_rate_cents"] == 999


def test_quote_line_snapshots_resolved_rate(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    quote = create_quote(
        db,
        actor=actor,
        customer_id=customer_id,
        valid_until=date(2026, 2, 1),
        hire_start_date=date(2026, 1, 5),
        hire_end_date=date(2026, 1, 19),  # 2 weeks
    )
    updated = add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="TUBE-48", quantity=10)
    line = updated["lines"][0]
    assert line["weekly_rate_cents"] == 720  # list 800 less customer 10%, no duration
    assert line["amount_cents"] == 10 * 2 * 720
