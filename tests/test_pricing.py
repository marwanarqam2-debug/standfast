from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.pricing import (
    apply_discount_bp,
    create_price_list,
    get_price_list,
    list_price_lists,
    price_history,
    remove_price_list_item,
    set_customer_pricing,
    set_price_list_item,
    set_price_list_status,
)
from standfast.pricing_resolve import (
    list_duration_discounts,
    remove_duration_discount,
    resolve_rate,
    set_duration_discount,
)
from standfast.store import Database


def seed(db: Database, actor: str) -> tuple[int, dict]:
    customer = create_customer(db, actor=actor, name="Acme")
    component = create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    return int(customer["id"]), component


def resolve(db: Database, customer_id: int, component: dict, **kw: object) -> dict:
    with db.read() as conn:
        return resolve_rate(
            conn,
            customer_id=customer_id,
            component=component,
            on_date=date(2026, 1, 5),
            weeks=int(kw.pop("weeks", 1)),
            **kw,  # type: ignore[arg-type]
        )


def test_apply_discount_half_up_boundaries() -> None:
    assert apply_discount_bp(1000, 0) == 1000
    assert apply_discount_bp(1000, 10000) == 0
    assert apply_discount_bp(105, 5000) == 53  # 52.5 rounds half up
    assert apply_discount_bp(115, 5000) == 58
    with pytest.raises(ValidationError):
        apply_discount_bp(100, 10001)
    with pytest.raises(ValidationError):
        apply_discount_bp(-1, 0)


def test_price_list_lifecycle_and_history(db: Database, actor: str) -> None:
    seed(db, actor)
    price_list = create_price_list(db, actor=actor, name="Trade 2026")
    assert price_list["status"] == "draft"
    with pytest.raises(ConflictError):
        create_price_list(db, actor=actor, name="Trade 2026")
    with pytest.raises(ValidationError):
        create_price_list(
            db,
            actor=actor,
            name="Bad",
            valid_from=date(2026, 2, 1),
            valid_to=date(2026, 1, 1),
        )
    item = set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
        reason="negotiated",
    )
    assert item["weekly_rate_cents"] == 800
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=750,
        reason="annual review",
    )
    history = price_history(db, sku="TUBE-48")
    assert [(h["old_rate_cents"], h["new_rate_cents"]) for h in history] == [
        (None, 800),
        (800, 750),
    ]
    assert get_price_list(db, int(price_list["id"]))["items"][0]["standard_rate_cents"] == 1000
    assert list_price_lists(db)[0]["item_count"] == 1
    remove_price_list_item(db, actor=actor, price_list_id=int(price_list["id"]), sku="TUBE-48")
    assert price_history(db)[-1]["new_rate_cents"] is None
    with pytest.raises(NotFoundError):
        remove_price_list_item(db, actor=actor, price_list_id=int(price_list["id"]), sku="TUBE-48")
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="archived")
    with pytest.raises(ConflictError):
        set_price_list_item(
            db,
            actor=actor,
            price_list_id=int(price_list["id"]),
            sku="TUBE-48",
            weekly_rate_cents=1,
        )
    with pytest.raises(ConflictError):
        set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    with pytest.raises(NotFoundError):
        get_price_list(db, 999)


def test_resolution_precedence_and_discounts(db: Database, actor: str) -> None:
    customer_id, component = seed(db, actor)
    # Standard rate, no discounts.
    result = resolve(db, customer_id, component)
    assert (result["weekly_rate_cents"], result["source"]) == (1000, "standard")
    # Explicit rate is final even with discounts configured.
    set_customer_pricing(db, actor=actor, customer_id=customer_id, discount_basis_points=1000)
    set_duration_discount(db, actor=actor, min_weeks=4, discount_basis_points=500)
    result = resolve(db, customer_id, component, weeks=8, explicit_rate_cents=1234)
    assert (result["weekly_rate_cents"], result["source"]) == (1234, "explicit")
    # Standard less customer 10% then duration 5%: 1000 -> 900 -> 855.
    result = resolve(db, customer_id, component, weeks=8)
    assert result["weekly_rate_cents"] == 855
    assert result["duration_discount_basis_points"] == 500
    # Below duration threshold: customer discount only.
    assert resolve(db, customer_id, component, weeks=3)["weekly_rate_cents"] == 900
    # Assigned active list beats standard; draft list does not.
    price_list = create_price_list(db, actor=actor, name="Trade")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
    )
    set_customer_pricing(
        db,
        actor=actor,
        customer_id=customer_id,
        pricing_tier="trade",
        price_list_id=int(price_list["id"]),
    )
    assert resolve(db, customer_id, component)["source"] == "standard"
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    result = resolve(db, customer_id, component)
    assert (result["base_rate_cents"], result["weekly_rate_cents"]) == (800, 720)
    # Validity window: list not yet valid on the hire date falls back.
    future = create_price_list(db, actor=actor, name="Future", valid_from=date(2027, 1, 1))
    set_price_list_item(
        db, actor=actor, price_list_id=int(future["id"]), sku="TUBE-48", weekly_rate_cents=100
    )
    set_price_list_status(db, actor=actor, price_list_id=int(future["id"]), status="active")
    set_customer_pricing(db, actor=actor, customer_id=customer_id, price_list_id=int(future["id"]))
    assert resolve(db, customer_id, component)["source"] == "standard"
    # Clearing the list and discount validation.
    cleared = set_customer_pricing(db, actor=actor, customer_id=customer_id, clear_price_list=True)
    assert cleared["price_list_id"] is None
    with pytest.raises(ValidationError):
        set_customer_pricing(db, actor=actor, customer_id=customer_id, pricing_tier="vip")
    with pytest.raises(ValidationError):
        set_customer_pricing(db, actor=actor, customer_id=customer_id, discount_basis_points=-1)
    with pytest.raises(ValidationError):
        set_customer_pricing(
            db, actor=actor, customer_id=customer_id, price_list_id=1, clear_price_list=True
        )
    with pytest.raises(NotFoundError):
        set_customer_pricing(db, actor=actor, customer_id=999, pricing_tier="trade")


def test_duration_discount_crud(db: Database, actor: str) -> None:
    set_duration_discount(
        db, actor=actor, min_weeks=12, discount_basis_points=1000, label="quarter"
    )
    set_duration_discount(db, actor=actor, min_weeks=4, discount_basis_points=500)
    set_duration_discount(db, actor=actor, min_weeks=4, discount_basis_points=600)
    rows = list_duration_discounts(db)
    assert [(r["min_weeks"], r["discount_basis_points"]) for r in rows] == [(4, 600), (12, 1000)]
    remove_duration_discount(db, actor=actor, min_weeks=4)
    with pytest.raises(NotFoundError):
        remove_duration_discount(db, actor=actor, min_weeks=4)
    with pytest.raises(ValidationError):
        set_duration_discount(db, actor=actor, min_weeks=0, discount_basis_points=1)


def test_preview_and_clone(db: Database, actor: str) -> None:
    from standfast.pricing_resolve import clone_price_list, preview_rate

    customer_id, _component = seed(db, actor)
    preview = preview_rate(
        db, customer_id=customer_id, sku="TUBE-48", on_date=date(2026, 1, 5), weeks=2
    )
    assert preview["weekly_rate_cents"] == 1000
    assert preview["source"] == "standard"
    with pytest.raises(NotFoundError):
        preview_rate(db, customer_id=999, sku="TUBE-48", on_date=date(2026, 1, 5), weeks=1)
    price_list = create_price_list(db, actor=actor, name="Trade")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
    )
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    clone = clone_price_list(
        db, actor=actor, price_list_id=int(price_list["id"]), name="Trade 2027"
    )
    assert clone["status"] == "draft"
    assert clone["items"][0]["weekly_rate_cents"] == 800
    with pytest.raises(ConflictError):
        clone_price_list(db, actor=actor, price_list_id=int(price_list["id"]), name="Trade")


def test_update_price_list_validity(db: Database, actor: str) -> None:
    from standfast.pricing import update_price_list_validity

    seed(db, actor)
    price_list = create_price_list(db, actor=actor, name="Trade")
    updated = update_price_list_validity(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    assert updated["valid_to"] == "2026-12-31"
    with pytest.raises(ValidationError):
        update_price_list_validity(
            db,
            actor=actor,
            price_list_id=int(price_list["id"]),
            valid_to=date(2025, 1, 1),
        )
    cleared = update_price_list_validity(
        db, actor=actor, price_list_id=int(price_list["id"]), clear_valid_to=True
    )
    assert cleared["valid_to"] is None
