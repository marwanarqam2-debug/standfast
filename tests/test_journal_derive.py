"""Journal derivation from invoices, payments and credit notes."""

from __future__ import annotations

from datetime import date

from standfast.accounts import install_standard_accounts
from standfast.catalogue import create_customer
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice, void_invoice
from standfast.journal import list_entries
from standfast.journal_derive import derive_journal
from standfast.payments import issue_credit_note, record_payment
from standfast.store import Database


def _issued_invoice(db: Database) -> int:
    customer = create_customer(db, actor="sam", name="Acme", credit_limit_cents=1_000_000)
    invoice = create_invoice(
        db, actor="sam", customer_id=int(customer["id"]), tax_rate_basis_points=2000
    )
    add_invoice_line(
        db,
        actor="sam",
        invoice_id=int(invoice["id"]),
        kind="manual",
        description="Scaffold hire",
        quantity=1,
        unit_price_cents=10_000,
    )
    issue_invoice(db, actor="sam", invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 10))
    return int(invoice["id"])


def test_derive_invoice_payment_credit_note(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    invoice_id = _issued_invoice(db)
    record_payment(
        db, actor="sam", invoice_id=invoice_id, amount_cents=5_000, paid_on=date(2026, 1, 20)
    )
    issue_credit_note(
        db,
        actor="sam",
        invoice_id=invoice_id,
        amount_cents=1_200,
        reason="Goodwill",
        issued_on=date(2026, 1, 21),
    )
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"invoice": 1, "payment": 1, "credit_note": 1}
    entries = list_entries(db)
    assert [e["total_cents"] for e in entries] == [12_000, 5_000, 1_200]
    # Idempotent: second run posts nothing.
    again = derive_journal(db, actor="sam")
    assert again["posted_total"] == 0
    assert again["already_posted"] == 3


def test_derive_through_date_limits(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    invoice_id = _issued_invoice(db)
    record_payment(
        db, actor="sam", invoice_id=invoice_id, amount_cents=5_000, paid_on=date(2026, 2, 1)
    )
    result = derive_journal(db, actor="sam", through_date=date(2026, 1, 31))
    assert result["posted"] == {"invoice": 1}
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"payment": 1}


def test_void_after_issue_posts_pair_netting_zero(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    invoice_id = _issued_invoice(db)
    void_invoice(
        db,
        actor="sam",
        invoice_id=invoice_id,
        reason="Raised in error",
        voided_on=date(2026, 1, 12),
    )
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"invoice": 1, "invoice_void": 1}
    with db.read() as conn:
        net = conn.execute(
            "SELECT COALESCE(SUM(debit_cents - credit_cents), 0) FROM journal_lines"
        ).fetchone()[0]
    assert net == 0
