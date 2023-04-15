"""Cross-hire conservation fuzz: borrowed units never touch owned pools.

Seeded and reproducible. Random orders, receipts, returns and
write-offs (valid and invalid mixed) must keep the availability
identity exact at every step: available = owned serviceable +
cross-hired on hand - committed, with the owned pools untouched
throughout and the doctor clean at the end.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from standfast.catalogue import create_component
from standfast.components import get_component
from standfast.cross_hire import (
    create_cross_hire,
    extend_cross_hire,
    list_cross_hire,
    receive_cross_hire,
    return_cross_hire,
)
from standfast.doctor import doctor_report
from standfast.errors import StandfastError
from standfast.store import Database

START = date(2026, 2, 2)


def _assert_identity(db: Database) -> None:
    row = get_component(db, "TUBE-FUZZ")
    assert row["stock_total"] == 20, "borrowed kit entered the owned pool"
    assert row["stock_damaged"] == 0
    assert row["stock_lost"] == 0
    on_hand = sum(int(order["on_hand_quantity"]) for order in list_cross_hire(db))
    assert row["cross_hired"] == on_hand
    assert row["owned_available"] == 20 - row["committed"]
    assert row["available"] == 20 + on_hand - row["committed"]
    assert row["available"] >= 0


def test_random_cross_hire_conserves_availability(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-FUZZ",
        name="Fuzz tube",
        category="tube",
        stock_total=20,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    rng = random.Random(20261224)  # noqa: S311 - seeded test generation
    order_ids: list[int] = []
    for step in range(150):
        action = rng.randrange(4)
        try:
            if action == 0 or not order_ids:
                order = create_cross_hire(
                    db,
                    actor=actor,
                    supplier_name=f"Lender {step}",
                    sku="TUBE-FUZZ",
                    quantity=rng.randrange(1, 15),
                    weekly_rate_cents=600,
                    period_from=START,
                    period_to=START + timedelta(days=14),
                )
                order_ids.append(int(order["id"]))
            elif action == 1:
                receive_cross_hire(
                    db,
                    actor=actor,
                    order_id=rng.choice(order_ids),
                    quantity=rng.randrange(1, 16),
                    received_on=START,
                )
            elif action == 2:
                return_cross_hire(
                    db,
                    actor=actor,
                    order_id=rng.choice(order_ids),
                    quantity=rng.randrange(0, 16),
                    written_off_quantity=rng.randrange(0, 4),
                    returned_on=START + timedelta(days=7),
                )
            else:
                extend_cross_hire(
                    db,
                    actor=actor,
                    order_id=rng.choice(order_ids),
                    new_period_to=START + timedelta(days=rng.randrange(7, 60)),
                    reason=f"fuzz {step}",
                )
        except StandfastError:
            pass  # invalid operations must change nothing; identity proves it
        _assert_identity(db)
    assert doctor_report(db)["status"] == "ok"
