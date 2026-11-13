"""Doctor checks for weather, subcontractor depth and disposal."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import _asset

from standfast.disposal import add_asset_item, create_lot, open_lot, record_bid
from standfast.disposal_award import award_lot
from standfast.doctor import doctor_report
from standfast.store import Database


def _problems(db: Database) -> set[str]:
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_round27_clean_then_dirty(db: Database, actor: str) -> None:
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
    award_lot(db, actor="pat", lot_id=int(lot["id"]), awarded_on=date(2026, 12, 27))
    assert _problems(db) == set()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE disposal_lots SET gain_loss_cents = gain_loss_cents + 1 WHERE id = ?",
            (int(lot["id"]),),
        )
    assert "disposal_award_coherence" in _problems(db)
