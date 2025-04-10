"""Settled disposal lots derive balanced journal entries."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import CLOSE, OPEN, _lot_with_asset

from standfast.accounts import install_standard_accounts
from standfast.assets import run_depreciation
from standfast.disposal import get_lot, open_lot, record_bid
from standfast.disposal_award import award_lot, settle_lot
from standfast.journal_derive import derive_journal
from standfast.store import Database


def test_settled_lot_journal(db: Database, actor: str) -> None:
    install_standard_accounts(db, actor=actor)
    lot_id, _asset_id = _lot_with_asset(db, actor, reserve=10_000)
    # one month depreciation: cost 100k, life 12, residual 0
    run_depreciation(db, actor=actor, period="2026-02")
    open_lot(db, actor=actor, lot_id=lot_id, opens_on=OPEN, closes_on=CLOSE)
    record_bid(
        db, actor=actor, lot_id=lot_id, bidder_name="Buyer", amount_cents=95_000, bid_on=OPEN
    )
    awarded = award_lot(db, actor="pat", lot_id=lot_id, awarded_on=CLOSE)
    accumulated = int(awarded["accumulated_cents"])
    assert accumulated > 0
    assert awarded["book_value_cents"] == 100_000 - accumulated
    assert awarded["gain_loss_cents"] == 95_000 - (100_000 - accumulated)
    # awarded but unsettled: no disposal entry derives yet
    first = derive_journal(db, actor=actor)
    assert "disposal_lot" not in first["posted"]
    settle_lot(
        db, actor=actor, lot_id=lot_id, settled_on=date(2026, 12, 29), payment_reference="BANK-9"
    )
    second = derive_journal(db, actor=actor)
    assert second["posted"].get("disposal_lot") == 1
    lot = get_lot(db, lot_id)
    assert lot["journal_entry"] is not None
    with db.read() as conn:
        lines = conn.execute(
            "SELECT a.system_key, l.debit_cents, l.credit_cents FROM journal_lines l"
            " JOIN chart_of_accounts a ON a.id = l.account_id"
            " JOIN journal_entries e ON e.id = l.entry_id"
            " WHERE e.source_key = ? ORDER BY a.code",
            (f"disposal_lot:{lot_id}",),
        ).fetchall()
    by_key = {row[0]: (row[1], row[2]) for row in lines}
    assert by_key["cash"] == (95_000, 0)
    assert by_key["accumulated_depreciation"] == (accumulated, 0)
    assert by_key["fixed_assets"] == (0, 100_000)
    gain = 95_000 - (100_000 - accumulated)
    assert by_key["disposal_gain_loss"] == ((0, gain) if gain >= 0 else (-gain, 0))
    assert sum(row[1] for row in lines) == sum(row[2] for row in lines)
    # idempotent
    third = derive_journal(db, actor=actor)
    assert "disposal_lot" not in third["posted"]
