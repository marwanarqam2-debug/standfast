"""Export includes weather, subcontractor depth and disposal (127)."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import _asset
from tests.test_subcontractor_depth import seed

from standfast.data_export import export_json
from standfast.disposal import add_asset_item, create_lot, open_lot, record_bid
from standfast.store import Database
from standfast.subcontractor_capacity import set_capacity
from standfast.subcontractor_depth import add_rate
from standfast.weather import record_weather


def test_export_includes_round27(db: Database, actor: str) -> None:
    record_weather(
        db,
        actor=actor,
        kind="forecast",
        valid_date=date(2026, 12, 28),
        condition="rain",
        wind_kmh=30,
        gust_kmh=45,
        rain_mm=4,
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
        crews_available=2,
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
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 152
    assert envelope["counts"]["weather_records"] == 1
    assert envelope["counts"]["subcontractor_rates"] == 1
    assert envelope["counts"]["subcontractor_capacity"] == 1
    assert envelope["counts"]["disposal_lots"] == 1
    assert envelope["counts"]["disposal_bids"] == 1
    exported_lot = envelope["entities"]["disposal_lots"][0]
    assert len(exported_lot["items"]) == 1
    assert "audit_log" not in envelope["counts"]
