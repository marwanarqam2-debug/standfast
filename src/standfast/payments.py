"""Payments and credit notes: settling an issued invoice.

Two rules shape everything here:

* **Overpayment is refused, never held as customer credit.** There is
  no customer-credit ledger to hold it in, and silently absorbing an
  extra zero is how a 100.00 payment becomes 1000.00 of phantom
  credit. The payer is told the exact balance; if a customer genuinely
  overpays outside the system, the excess is refunded or credited
  explicitly, with a reason, not absorbed.
* **Corrections are credit notes, not edits or voids.** Once money has
  moved against an invoice, the invoice stands as issued and a credit
  note -- referenced ``CN-000001`` and carrying a reason -- reduces
  what is owed. A credit note cannot exceed the balance either: it
  settles a debt, it does not create one in reverse.

Payments and credit notes cannot predate the invoice they settle.
Post-dated payments (a cheque dated next week) are allowed: the date
is when the money is effective, and the balance derivation does not
care about the order money arrives in.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.invoicing import load_invoice
from standfast.store import Database, Row
from standfast.validate import optional_text, require_actor, require_choice, require_text

PAYMENT_METHODS = ("bank_transfer", "card", "cash", "cheque", "other")


def _payable_invoice(conn: sqlite3.Connection, invoice_id: int, *, as_of: date) -> Row:
    invoice = load_invoice(conn, invoice_id, as_of=as_of)
    if invoice["lifecycle_status"] != "issued":
        raise StateError(
            f"invoice {invoice['reference']} is {invoice['lifecycle_status']};"
            " only an issued invoice can be settled",
            code="invoice_not_payable",
        )
    return invoice


def record_payment(
    db: Database,
    *,
    actor: str,
    invoice_id: int,
    amount_cents: int,
    paid_on: date | None = None,
    method: str = "bank_transfer",
    reference: str | None = None,
) -> Row:
    """Record a payment against an issued invoice, partial or in full.

    Returns the invoice with its derived status and balance after the
    payment, plus the payment itself under ``payment``.
    """
    actor = require_actor(actor)
    if amount_cents <= 0:
        raise ValidationError("payment amount must be positive", code="payment_amount_invalid")
    clean_method = require_choice(method, PAYMENT_METHODS, field="method")
    clean_reference = optional_text(reference, field="payment reference", max_length=100)
    paid = paid_on or date.today()
    with db.transaction() as conn:
        invoice = _payable_invoice(conn, invoice_id, as_of=paid)
        if paid < date.fromisoformat(str(invoice["issued_on"])):
            raise ValidationError(
                f"payment date {paid.isoformat()} is before invoice"
                f" {invoice['reference']} was issued on {invoice['issued_on']}",
                code="payment_before_issue",
            )
        balance = int(invoice["balance_cents"])
        if balance <= 0:
            raise ConflictError(
                f"invoice {invoice['reference']} has nothing to pay (balance {balance} cents)",
                code="payment_not_due",
            )
        if amount_cents > balance:
            raise ConflictError(
                f"payment of {amount_cents} cents exceeds the balance of"
                f" {balance} cents on invoice {invoice['reference']};"
                " overpayments are refused, not held as credit",
                code="payment_exceeds_balance",
            )
        cursor = conn.execute(
            "INSERT INTO payments (invoice_id, paid_on, amount_cents, method, reference,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                invoice_id,
                paid.isoformat(),
                amount_cents,
                clean_method,
                clean_reference,
                actor,
                db.now_iso(),
            ),
        )
        payment_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="invoice.payment",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={
                "reference": invoice["reference"],
                "payment_id": payment_id,
                "amount_cents": amount_cents,
                "method": clean_method,
            },
        )
        updated = load_invoice(conn, invoice_id, as_of=paid)
        updated["payment"] = {
            "id": payment_id,
            "invoice_id": invoice_id,
            "paid_on": paid.isoformat(),
            "amount_cents": amount_cents,
            "method": clean_method,
            "reference": clean_reference,
        }
        return updated


def issue_credit_note(
    db: Database,
    *,
    actor: str,
    invoice_id: int,
    amount_cents: int,
    reason: str,
    issued_on: date | None = None,
) -> Row:
    """Credit part or all of an issued invoice's balance, with a reason.

    Returns the invoice after the credit, plus the credit note itself
    under ``credit_note``.
    """
    actor = require_actor(actor)
    if amount_cents <= 0:
        raise ValidationError(
            "credit note amount must be positive", code="credit_note_amount_invalid"
        )
    clean_reason = require_text(reason, field="credit note reason")
    issued = issued_on or date.today()
    with db.transaction() as conn:
        invoice = _payable_invoice(conn, invoice_id, as_of=issued)
        if issued < date.fromisoformat(str(invoice["issued_on"])):
            raise ValidationError(
                f"credit note date {issued.isoformat()} is before invoice"
                f" {invoice['reference']} was issued on {invoice['issued_on']}",
                code="credit_note_before_issue",
            )
        balance = int(invoice["balance_cents"])
        if balance <= 0:
            raise ConflictError(
                f"invoice {invoice['reference']} has no balance to credit"
                f" (balance {balance} cents)",
                code="credit_note_not_due",
            )
        if amount_cents > balance:
            raise ConflictError(
                f"credit note of {amount_cents} cents exceeds the balance of"
                f" {balance} cents on invoice {invoice['reference']}",
                code="credit_note_exceeds_balance",
            )
        cursor = conn.execute(
            "INSERT INTO credit_notes (reference, invoice_id, issued_on, amount_cents,"
            " reason, created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (invoice_id, issued.isoformat(), amount_cents, clean_reason, actor, db.now_iso()),
        )
        credit_note_id = int(cursor.lastrowid or 0)
        reference = f"CN-{credit_note_id:06d}"
        conn.execute(
            "UPDATE credit_notes SET reference = ? WHERE id = ?", (reference, credit_note_id)
        )
        db.audit(
            conn,
            actor=actor,
            action="invoice.credit_note",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={
                "reference": invoice["reference"],
                "credit_note_reference": reference,
                "amount_cents": amount_cents,
                "reason": clean_reason,
            },
        )
        updated = load_invoice(conn, invoice_id, as_of=issued)
        updated["credit_note"] = {
            "id": credit_note_id,
            "reference": reference,
            "invoice_id": invoice_id,
            "issued_on": issued.isoformat(),
            "amount_cents": amount_cents,
            "reason": clean_reason,
        }
        return updated
