"""API methods for weather, subcontractor depth and disposal."""

from __future__ import annotations

from tests.test_api import rpc
from tests.test_disposal import _asset
from tests.test_subcontractor_depth import seed

from standfast.disposal import add_asset_item
from standfast.store import Database


def test_round27_methods(db: Database, actor: str) -> None:
    status, envelope = rpc(
        db,
        "weather.record",
        {
            "kind": "forecast",
            "valid_date": "2026-12-28",
            "condition": "storm",
            "wind_kmh": 65,
            "gust_kmh": 90,
        },
        actor=actor,
    )
    assert status == 200, envelope
    assert envelope["result"]["at_risk"] is True
    status, envelope = rpc(db, "weather.for_date", {"on_date": "2026-12-28"})
    assert status == 200 and envelope["result"]["known"] is True
    status, envelope = rpc(db, "weather.risk", {"date_from": "2026-12-28", "date_to": "2026-12-28"})
    assert status == 200 and envelope["result"]["jobs"] == []

    sub_id, _hire_id = seed(db, actor)
    status, envelope = rpc(db, "subcontractor.scorecard", {"id": sub_id})
    assert status == 200 and envelope["result"]["score"] is None
    status, envelope = rpc(db, "subcontractor.preferred", {})
    assert status == 200 and len(envelope["result"]["unscored"]) == 1

    status, envelope = rpc(
        db, "disposal.create", {"title": "Surplus", "reserve_cents": 10_000}, actor=actor
    )
    assert status == 200, envelope
    lot_id = envelope["result"]["id"]
    add_asset_item(db, actor=actor, lot_id=lot_id, asset_id=_asset(db, actor))
    status, envelope = rpc(
        db,
        "disposal.open",
        {"id": lot_id, "opens_on": "2026-12-20", "closes_on": "2026-12-27"},
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(
        db,
        "disposal.bid",
        {"id": lot_id, "bidder_name": "Buyer", "amount_cents": 20_000, "bid_on": "2026-12-21"},
        actor=actor,
    )
    assert status == 200 and envelope["result"]["reserve_met"] is True
    status, envelope = rpc(db, "disposal.list", {"status": "open"})
    assert status == 200 and len(envelope["result"]) == 1


def test_round27_report_methods(db: Database, actor: str) -> None:
    status, envelope = rpc(db, "weather.coverage", {"as_of": "2026-12-26", "days": 3})
    assert status == 200 and envelope["result"]["unknown_days"] == 3
    status, envelope = rpc(db, "subcontractor.rate_expiry", {"as_of": "2026-12-26"})
    assert status == 200 and envelope["result"]["rates"] == []
    status, envelope = rpc(db, "disposal.ageing", {"as_of": "2026-12-26"})
    assert status == 200 and envelope["result"]["open_lots"] == []
