"""KPI thresholds, alerts and trend arithmetic."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_intake import seed

from standfast.errors import NotFoundError, ValidationError
from standfast.kpi import capture_snapshot
from standfast.kpi_reports import (
    clear_threshold,
    kpi_alerts,
    kpi_trend,
    list_thresholds,
    set_threshold,
)
from standfast.store import Database


def test_threshold_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        set_threshold(db, actor=actor, kpi_key="units_out")
    with pytest.raises(ValidationError):
        set_threshold(db, actor=actor, kpi_key="units_out", min_value=10, max_value=5)
    with pytest.raises(NotFoundError):
        set_threshold(db, actor=actor, kpi_key="nope", min_value=1)
    row = set_threshold(db, actor=actor, kpi_key="units_out", max_value=100)
    assert row["unit"] == "units"
    row = set_threshold(db, actor=actor, kpi_key="units_out", min_value=1, max_value=200)
    assert row["min_value"] == 1 and row["max_value"] == 200
    assert [t["kpi_key"] for t in list_thresholds(db)] == ["units_out"]
    assert clear_threshold(db, actor=actor, kpi_key="units_out")["cleared"] is True
    with pytest.raises(NotFoundError):
        clear_threshold(db, actor=actor, kpi_key="units_out")


def test_alerts_breach_kinds_and_exit_code(db: Database, actor: str) -> None:
    seed(db, actor)
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    set_threshold(db, actor=actor, kpi_key="serviceable_stock", min_value=1000)
    set_threshold(db, actor=actor, kpi_key="available_units", max_value=100)
    set_threshold(db, actor=actor, kpi_key="collection_bp", min_value=5000)
    set_threshold(db, actor=actor, kpi_key="customers_active", min_value=1)
    result = kpi_alerts(db)
    assert result["exit_code"] == 1
    assert result["thresholds_checked"] == 4
    breaches = {alert["kpi_key"]: alert["breach"] for alert in result["alerts"]}
    assert breaches == {
        "serviceable_stock": "below_min",
        "available_units": "above_max",
        "collection_bp": "no_value",
    }


def test_alerts_clean_when_within_thresholds(db: Database, actor: str) -> None:
    seed(db, actor)
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    set_threshold(db, actor=actor, kpi_key="serviceable_stock", min_value=100, max_value=1000)
    result = kpi_alerts(db, as_of=date(2026, 2, 1))
    assert result["exit_code"] == 0 and result["alerts"] == []


def test_trend_delta_and_delta_bp(db: Database, actor: str) -> None:
    seed(db, actor)
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 1))
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_total = 750 WHERE sku = 'TUBE-48'")
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 8))
    trend = kpi_trend(db, keys=["serviceable_stock", "collection_bp"])
    assert trend["snapshot_days"] == 2
    stock = trend["trends"][0]
    assert stock["first"]["value"] == 500 and stock["last"]["value"] == 750
    assert stock["delta"] == 250 and stock["delta_bp"] == 5000
    assert stock["min_value"] == 500 and stock["max_value"] == 750
    collection = trend["trends"][1]
    assert collection["first"] is None and collection["delta"] is None
    assert collection["delta_bp"] is None
    with pytest.raises(NotFoundError):
        kpi_trend(db, keys=["bogus"])
