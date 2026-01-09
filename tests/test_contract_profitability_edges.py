"""Contract profitability edges: negative margin, preview isolation."""

from __future__ import annotations

from datetime import date

from tests.test_contract_profitability import NOW, _seed

from standfast.contract_profitability import contract_profitability, renewal_inputs
from standfast.store import Database


def test_rebate_can_make_contract_loss_making(db: Database) -> None:
    _seed(db)
    with db.transaction() as conn:
        conn.execute("UPDATE contract_rebate_accruals SET rebate_cents = 20000")
    result = contract_profitability(db, contract_id=1)
    assert result["margin_cents"] == 11_000 - 20_000
    assert result["margin_bp"] < 0
    renewal = renewal_inputs(db, contract_id=1, as_of=date(2026, 6, 1))
    assert renewal["recommendation"] == "do_not_renew_on_current_terms"
    assert any("below break-even" in reason for reason in renewal["reasons"])


def test_unaccrued_preview_never_enters_margin(db: Database) -> None:
    _seed(db)
    with db.transaction() as conn:
        conn.execute("DELETE FROM contract_rebate_accruals")
        conn.execute(
            "INSERT INTO invoices (reference, customer_id, contract_id, status,"
            " issued_on, due_on, subtotal_cents, total_cents, created_by, created_at)"
            " VALUES ('INV-1', 1, 1, 'issued', '2026-03-01', '2026-03-31',"
            " 11000, 11000, 'sam', ?)",
            (NOW,),
        )
    result = contract_profitability(db, contract_id=1)
    # 5% tier on 11,000c invoiced spend previews 550c, but
    # nothing is accrued, so the margin does not carry it.
    assert result["rebate_preview_cents"] == 550
    assert result["rebate_accrued_cents"] == 0
    assert result["margin_cents"] == 11_000
