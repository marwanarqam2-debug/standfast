from __future__ import annotations

import pytest

from standfast.catalogue import create_component, get_component, update_component
from standfast.errors import ValidationError
from standfast.store import Database


def test_component_volume_create_and_update(db: Database, actor: str) -> None:
    component = create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=10,
        weight_grams=15000,
        volume_litres=40,
    )
    assert component["volume_litres"] == 40
    updated = update_component(db, actor=actor, sku="BOARD-225", volume_litres=45)
    assert updated["volume_litres"] == 45
    assert get_component(db, "BOARD-225")["volume_litres"] == 45
    with pytest.raises(ValidationError):
        update_component(db, actor=actor, sku="BOARD-225", volume_litres=-1)
    # Unrecorded volume defaults to 0, the honest-unknown convention.
    other = create_component(
        db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=1
    )
    assert other["volume_litres"] == 0
