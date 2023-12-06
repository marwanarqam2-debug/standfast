"""KPI capture: exact values, ratio denominators, idempotence."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_intake import seed

from standfast.errors import NotFoundError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.kpi import KPI_KEYS, capture_snapshot, get_snapshot, list_snapshots
from standfast.store import Database

DAY = date(2026, 2, 1)


def test_capture_empty_yard_ratios_are_none_not_zero(db: Database, actor: str) -> None:
    snapshot = capture_snapshot(db, actor=actor, as_of=DAY)
    assert snapshot["created"] is True
    assert set(snapshot["values"]) == set(KPI_KEYS)
    assert snapshot["values"]["units_out"]["value"] == 0
    utilisation = snapshot["values"]["utilisation_bp"]
    assert utilisation["value"] is None
    assert utilisation["numerator"] == 0 and utilisation["denominator"] == 0
    assert snapshot["values"]["collection_bp"]["value"] is None


def test_capture_exact_values_and_ratio(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)  # 500 tubes in stock
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=DAY,
        expected_end_date=date(2026, 2, 15),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=125)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    snapshot = capture_snapshot(db, actor=actor, as_of=DAY)
    values = snapshot["values"]
    assert values["units_committed"]["value"] == 125
    assert values["serviceable_stock"]["value"] == 500
    assert values["available_units"]["value"] == 375
    assert values["utilisation_bp"]["value"] == 2500
    assert values["utilisation_bp"]["numerator"] == 125
    assert values["utilisation_bp"]["denominator"] == 500
    assert values["customers_active"]["value"] == 1


def test_capture_idempotent_per_day_and_replace_explicit(db: Database, actor: str) -> None:
    seed(db, actor)
    first = capture_snapshot(db, actor=actor, as_of=DAY)
    assert first["values"]["serviceable_stock"]["value"] == 500
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_total = 600 WHERE sku = 'TUBE-48'")
    again = capture_snapshot(db, actor=actor, as_of=DAY)
    assert again["created"] is False and again["replaced"] is False
    assert again["values"]["serviceable_stock"]["value"] == 500  # frozen
    replaced = capture_snapshot(db, actor=actor, as_of=DAY, replace=True)
    assert replaced["replaced"] is True
    assert replaced["values"]["serviceable_stock"]["value"] == 600
    assert replaced["replaced_by"] == actor


def test_get_and_list_snapshots(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        get_snapshot(db)
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 1))
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 2))
    assert get_snapshot(db)["as_of"] == "2026-01-02"
    assert get_snapshot(db, as_of=date(2026, 1, 1))["as_of"] == "2026-01-01"
    rows = list_snapshots(db, from_date=date(2026, 1, 2))
    assert [row["as_of"] for row in rows] == ["2026-01-02"]
    assert rows[0]["value_count"] == len(KPI_KEYS)
    with pytest.raises(NotFoundError):
        get_snapshot(db, as_of=date(2026, 1, 3))
