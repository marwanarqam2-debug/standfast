"""KPI registry includes weather, subcontractor and disposal keys."""

from __future__ import annotations

from datetime import date

from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.store import Database
from standfast.weather import record_weather


def test_round27_kpis(db: Database, actor: str) -> None:
    assert len(KPI_KEYS) == 66
    record_weather(
        db,
        actor=actor,
        kind="observation",
        valid_date=date(2026, 12, 26),
        condition="storm",
        wind_kmh=65,
        gust_kmh=90,
    )
    snapshot = capture_snapshot(db, actor=actor, as_of=date(2026, 12, 26))
    values = {key: row["value"] for key, row in snapshot["values"].items()}
    assert values["weather_storm_records_30d"] == 1
    assert values["subcontractor_open_critical_defects"] == 0
    assert values["disposal_awaiting_settlement_cents"] == 0
