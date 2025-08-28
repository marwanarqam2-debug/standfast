"""Disposal lot document rendering."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import _asset

from standfast.disposal import add_asset_item, create_lot, open_lot, record_bid
from standfast.disposal_award import award_lot
from standfast.documents.core import DOCUMENT_KINDS, render_text
from standfast.documents.disposal import disposal_lot_document
from standfast.store import Database


def test_disposal_document(db: Database, actor: str) -> None:
    assert "disposal_lot" in DOCUMENT_KINDS
    assert len(DOCUMENT_KINDS) == 25
    lot = create_lot(db, actor=actor, title="Surplus <forklift>", reserve_cents=80_000)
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
        amount_cents=110_000,
        bid_on=date(2026, 12, 21),
    )
    award_lot(db, actor="pat", lot_id=int(lot["id"]), awarded_on=date(2026, 12, 27))
    document = disposal_lot_document(db, int(lot["id"]), issued_on=date(2026, 12, 28))
    text = render_text(document)
    assert "LOT-000001" in text
    assert "Gain/loss" in text
    assert "100.00" in text  # gain 10,000 cents
