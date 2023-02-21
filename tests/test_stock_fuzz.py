"""Stock conservation fuzz: random adjustments, invariants every step.

Seeded and reproducible. Valid and invalid adjustments are mixed:
invalid ones must fail with a typed error and change nothing, valid
ones must keep owned/damaged/lost/available coherent, and the
doctor must stay clean throughout.
"""

from __future__ import annotations

import random

import pytest

from standfast.components import adjust_stock, create_component, get_component, repair_stock
from standfast.doctor import doctor_report
from standfast.errors import StandfastError
from standfast.store import Database


def test_random_stock_adjustments_conserve_pools(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-FUZZ",
        name="Fuzz tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=100,
    )
    rng = random.Random(20261224)  # noqa: S311 - seeded test generation
    for step in range(200):
        before = get_component(db, "TUBE-FUZZ")
        delta = rng.randrange(-30, 31)
        try:
            adjust_stock(db, actor=actor, sku="TUBE-FUZZ", delta=delta, reason=f"fuzz {step}")
        except StandfastError:
            after = get_component(db, "TUBE-FUZZ")
            assert after["stock_total"] == before["stock_total"], "failed adjust changed stock"
        row = get_component(db, "TUBE-FUZZ")
        assert row["stock_total"] >= 0
        assert row["stock_damaged"] >= 0
        assert row["stock_lost"] >= 0
        assert row["stock_damaged"] + row["stock_lost"] <= row["stock_total"]
        assert row["available"] == (
            row["stock_total"] - row["stock_damaged"] - row["stock_lost"] - row["committed"]
        )
        assert row["available"] >= 0
    assert doctor_report(db)["status"] == "ok"


def test_repair_never_exceeds_damaged_pool(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="BOARD-FUZZ",
        name="Fuzz board",
        category="board",
        stock_total=20,
        weekly_hire_rate_cents=50,
    )
    rng = random.Random(7)  # noqa: S311 - seeded test generation
    for _ in range(50):
        quantity = rng.randrange(1, 30)
        with pytest.raises(StandfastError):
            # Nothing is damaged, so any repair must be refused.
            repair_stock(db, actor=actor, sku="BOARD-FUZZ", quantity=quantity)
        row = get_component(db, "BOARD-FUZZ")
        assert row["stock_damaged"] == 0
        assert row["available"] == 20
