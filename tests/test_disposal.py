"""Disposal lots: lifecycle, bids, award gain/loss, unsold, relist."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.assets import create_asset, get_asset
from standfast.catalogue import create_component
from standfast.components import get_component
from standfast.disposal import (
    add_asset_item,
    add_component_item,
    cancel_lot,
    create_lot,
    get_lot,
    list_lots,
    open_lot,
    record_bid,
    remove_item,
    withdraw_bid,
)
from standfast.disposal_award import (
    allocate_proceeds,
    award_lot,
    close_unsold,
    disposal_report,
    relist_lot,
    settle_lot,
)
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database

OPEN = date(2026, 12, 20)
CLOSE = date(2026, 12, 27)


def _asset(db: Database, actor: str, cost: int = 100_000, name: str = "Forklift") -> int:
    asset = create_asset(
        db,
        actor=actor,
        kind="equipment",
        name=name,
        acquired_on=date(2026, 1, 15),
        cost_cents=cost,
        life_months=12,
    )
    return int(asset["id"])


def _lot_with_asset(db: Database, actor: str, reserve: int = 80_000) -> tuple[int, int]:
    asset_id = _asset(db, actor)
    lot = create_lot(db, actor=actor, title="Surplus forklift", reserve_cents=reserve)
    add_asset_item(db, actor=actor, lot_id=int(lot["id"]), asset_id=asset_id)
    return int(lot["id"]), asset_id


def test_allocate_proceeds_exact() -> None:
    assert allocate_proceeds(100, [1, 1, 1]) == [34, 33, 33]
    assert allocate_proceeds(90_000, [60_000, 30_000]) == [60_000, 30_000]
    assert allocate_proceeds(101, [0, 0]) == [51, 50]
    assert allocate_proceeds(5, []) == []


def test_award_gain_loss_and_settle(db: Database, actor: str) -> None:
    lot_id, asset_id = _lot_with_asset(db, actor)
    component = create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=50
    )
    add_component_item(
        db,
        actor=actor,
        lot_id=lot_id,
        component_id=int(component["id"]),
        quantity=10,
        book_value_cents=20_000,
    )
    opened = open_lot(db, actor=actor, lot_id=lot_id, opens_on=OPEN, closes_on=CLOSE)
    assert opened["items_book_value_cents"] == 120_000
    record_bid(
        db, actor=actor, lot_id=lot_id, bidder_name="Buyer A", amount_cents=90_000, bid_on=OPEN
    )
    with pytest.raises(ConflictError):
        record_bid(
            db,
            actor=actor,
            lot_id=lot_id,
            bidder_name="Buyer B",
            amount_cents=90_000,
            bid_on=OPEN,
        )
    record_bid(
        db,
        actor=actor,
        lot_id=lot_id,
        bidder_name="Buyer B",
        amount_cents=132_000,
        bid_on=CLOSE,
    )
    # creator cannot award; award before close refused
    with pytest.raises(StateError):
        award_lot(db, actor=actor, lot_id=lot_id, awarded_on=CLOSE)
    with pytest.raises(ValidationError):
        award_lot(db, actor="pat", lot_id=lot_id, awarded_on=date(2026, 12, 26))
    awarded = award_lot(db, actor="pat", lot_id=lot_id, awarded_on=CLOSE)
    assert awarded["status"] == "awarded"
    assert awarded["proceeds_cents"] == 132_000
    assert awarded["book_value_cents"] == 120_000
    assert awarded["gain_loss_cents"] == 12_000
    asset = get_asset(db, asset_id)
    assert asset["status"] == "disposed"
    # allocation by book value: 100k/120k of 132k = 110k exactly
    assert asset["disposal_proceeds_cents"] == 110_000
    assert asset["disposal_gain_loss_cents"] == 10_000
    assert get_component(db, "BOARD-225")["stock_total"] == 40
    settled = settle_lot(
        db, actor=actor, lot_id=lot_id, settled_on=date(2026, 12, 29), payment_reference="BANK-1"
    )
    assert settled["status"] == "settled"
    report = disposal_report(db, year=2026)
    assert report["sold_lots"] == 1
    assert report["gain_loss_cents"] == 12_000
    assert report["awaiting_settlement_cents"] == 0


def test_unsold_returns_items_and_relists(db: Database, actor: str) -> None:
    lot_id, asset_id = _lot_with_asset(db, actor, reserve=80_000)
    open_lot(db, actor=actor, lot_id=lot_id, opens_on=OPEN, closes_on=CLOSE)
    record_bid(db, actor=actor, lot_id=lot_id, bidder_name="Low", amount_cents=50_000, bid_on=OPEN)
    with pytest.raises(StateError) as raised:
        award_lot(db, actor="pat", lot_id=lot_id, awarded_on=CLOSE)
    assert raised.value.code == "disposal_reserve_not_met"
    unsold = close_unsold(db, actor=actor, lot_id=lot_id, closed_on=CLOSE)
    assert unsold["status"] == "unsold"
    assert get_asset(db, asset_id)["status"] == "in_service"
    relisted = relist_lot(db, actor=actor, lot_id=lot_id, reserve_cents=40_000)
    assert relisted["status"] == "draft"
    assert relisted["reserve_cents"] == 40_000
    assert len(relisted["items"]) == 1
    assert relisted["reference"] != unsold["reference"]


def test_lot_guards(db: Database, actor: str) -> None:
    lot = create_lot(db, actor=actor, title="Empty")
    with pytest.raises(StateError):
        open_lot(db, actor=actor, lot_id=int(lot["id"]), opens_on=OPEN, closes_on=CLOSE)
    asset_id = _asset(db, actor)
    add_asset_item(db, actor=actor, lot_id=int(lot["id"]), asset_id=asset_id)
    other = create_lot(db, actor=actor, title="Other")
    with pytest.raises(ConflictError):
        add_asset_item(db, actor=actor, lot_id=int(other["id"]), asset_id=asset_id)
    item_id = int(get_lot(db, int(lot["id"]))["items"][0]["id"])
    remove_item(db, actor=actor, lot_id=int(lot["id"]), item_id=item_id)
    assert get_lot(db, int(lot["id"]))["items"] == []
    cancelled = cancel_lot(db, actor=actor, lot_id=int(other["id"]), reason="changed mind")
    assert cancelled["status"] == "cancelled"
    assert len(list_lots(db)) == 2


def test_withdrawn_bid_stops_counting(db: Database, actor: str) -> None:
    lot_id, _asset_id = _lot_with_asset(db, actor, reserve=10_000)
    open_lot(db, actor=actor, lot_id=lot_id, opens_on=OPEN, closes_on=CLOSE)
    record_bid(db, actor=actor, lot_id=lot_id, bidder_name="A", amount_cents=90_000, bid_on=OPEN)
    bid_id = int(get_lot(db, lot_id)["bids"][0]["id"])
    withdrawn = withdraw_bid(db, actor=actor, bid_id=bid_id, reason="bidder withdrew")
    assert withdrawn["highest_bid"] is None
    assert withdrawn["reserve_met"] is False
    with pytest.raises(ValidationError):
        record_bid(
            db,
            actor=actor,
            lot_id=lot_id,
            bidder_name="Late",
            amount_cents=95_000,
            bid_on=date(2026, 12, 28),
        )


def test_disposal_ageing(db: Database, actor: str) -> None:
    from standfast.disposal_award import disposal_ageing

    lot_id, _asset_id = _lot_with_asset(db, actor, reserve=10_000)
    open_lot(db, actor=actor, lot_id=lot_id, opens_on=OPEN, closes_on=CLOSE)
    record_bid(
        db,
        actor=actor,
        lot_id=lot_id,
        bidder_name="Buyer",
        amount_cents=20_000,
        bid_on=OPEN,
    )
    ageing = disposal_ageing(db, as_of=date(2026, 12, 29))
    assert ageing["past_close"] == 1
    assert ageing["exit_code"] == 1
    assert ageing["open_lots"][0]["reserve_met"] is True
    award_lot(db, actor="pat", lot_id=lot_id, awarded_on=CLOSE)
    ageing = disposal_ageing(db, as_of=date(2027, 1, 5))
    assert ageing["past_close"] == 0
    assert ageing["awaiting_settlement_cents"] == 20_000
    assert ageing["awarded_unsettled"][0]["days_since_award"] == 9
