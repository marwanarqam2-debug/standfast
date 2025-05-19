"""Metrics sections for weather, subcontractor depth and disposal."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import _asset
from tests.test_subcontractor_depth import seed

from standfast.analytics.metrics import collect_metrics
from standfast.disposal import add_asset_item, create_lot, open_lot, record_bid
from standfast.store import Database
from standfast.subcontractor_capacity import set_capacity
from standfast.subcontractor_depth import add_rate
from standfast.weather import record_weather

AS_OF = date(2026, 12, 26)


def test_round27_metrics_sections(db: Database, actor: str) -> None:
    record_weather(
        db,
        actor=actor,
        kind="forecast",
        valid_date=date(2026, 12, 28),
        condition="storm",
        wind_kmh=65,
        gust_kmh=90,
        rain_mm=12,
    )
    sub_id, _hire_id = seed(db, actor)
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="crew",
        rate_cents=45_000,
        valid_from=date(2026, 1, 1),
    )
    set_capacity(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        capacity_date=date(2026, 12, 28),
        crews_available=3,
    )
    lot = create_lot(db, actor=actor, title="Surplus", reserve_cents=10_000)
    add_asset_item(db, actor=actor, lot_id=int(lot["id"]), asset_id=_asset(db, actor))
    open_lot(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        opens_on=date(2026, 12, 20),
        closes_on=date(2026, 12, 27),
    )
    record_bid(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        bidder_name="Buyer",
        amount_cents=20_000,
        bid_on=date(2026, 12, 21),
    )
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["weather"]["forecasts_next_7_days"] == 1
    assert metrics["weather"]["max_forecast_wind_next_7_days"] == 65
    assert metrics["weather"]["by_status"] == {"active": 1, "superseded": 0}
    assert metrics["subcontractor_depth"]["active_framework_rates"] == 1
    assert metrics["subcontractor_depth"]["crews_stated_next_14_days"] == 3
    assert metrics["disposal"]["open_lots"] == 1
    assert metrics["disposal"]["active_bids"] == 1
    assert metrics["disposal"]["by_status"]["open"] == 1
