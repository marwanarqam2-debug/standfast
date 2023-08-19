"""Property checks: kit availability bounds, credit score bounds."""

from __future__ import annotations

import random
from datetime import date, timedelta

from tests.test_credit import _invoice

from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.credit import score_customer
from standfast.kit_reports import kit_availability
from standfast.kits import create_kit, set_kit_item
from standfast.store import Database


def test_kit_availability_never_exceeds_any_ingredient(db: Database, actor: str) -> None:
    rng = random.Random(20261225)  # noqa: S311 - seeded test data
    stocks = {}
    for index in range(4):
        sku = f"PART-{index}"
        stocks[sku] = rng.randint(0, 60)
        create_component(
            db,
            actor=actor,
            sku=sku,
            name=sku,
            category="other",
            stock_total=stocks[sku],
        )
    kit = create_kit(db, actor=actor, code="PROP-KIT", name="Property kit")
    quantities = {}
    for sku in stocks:
        quantities[sku] = rng.randint(1, 9)
        set_kit_item(db, actor=actor, kit_id=kit["id"], sku=sku, quantity=quantities[sku])
    result = kit_availability(db, kit["id"])
    expected = min(stocks[sku] // quantities[sku] for sku in stocks)
    assert result["available_kits"] == expected
    for item in result["items"]:
        assert result["available_kits"] * quantities[item["sku"]] <= stocks[item["sku"]]


def test_credit_score_always_within_bounds(db: Database, actor: str) -> None:
    rng = random.Random(20261225)  # noqa: S311 - seeded test data
    for trial in range(12):
        customer = create_customer(
            db,
            actor=actor,
            name=f"Customer {trial}",
            credit_limit_cents=rng.choice([0, 5000, 50000]),
        )
        issued_count = rng.randint(1, 8)
        for index in range(issued_count):
            issued = date(2026, 1, 1) + timedelta(days=rng.randint(0, 300))
            due = issued + timedelta(days=30)
            paid = due + timedelta(days=rng.randint(-20, 90)) if rng.random() < 0.8 else None
            _invoice(
                db,
                customer["id"],
                reference=f"INV-{trial}-{index}",
                issued=issued.isoformat(),
                due=due.isoformat(),
                total=rng.randint(100, 20000),
                paid_on=paid.isoformat() if paid else None,
            )
        result = score_customer(db, customer["id"], as_of=date(2027, 6, 1))
        assert result["score"] is not None
        assert 0 <= result["score"] <= 1000
        assert result["score"] == (
            result["timeliness_points"]
            + result["overdue_points"]
            + result["utilisation_points"]
            + result["tenure_points"]
            + result["volume_points"]
        )
        assert result["recommended_limit_cents"] >= 0
