"""Deriving journal entries from operational money events.

Derivation is a scan, not a hook: operational services never post
to the journal as a side effect, so a yard that does not use the
journal pays nothing for it, and a yard that starts using it can
derive history in one run. Each candidate carries a unique
``source_key``; already-posted keys are skipped, entries dated in
a locked period are reported as blocked (never backdated into the
next open month -- that would falsify both months), and zero-value
events are counted as skipped rather than posted as empty entries.

Posting rules (integer cents, USD):

* invoice issued: Dr accounts receivable (total), Dr customer
  deposits (deposit applied), Cr hire revenue (subtotal), Cr tax
  payable (tax). A deposit larger than the bill flips the
  receivable line to a credit -- money owed back to the customer.
* invoice voided after derivation: the exact reversal, dated the
  void date. A void invoice never derived needs no entry.
* payment: Dr cash, Cr accounts receivable.
* credit note: Dr hire revenue, Cr accounts receivable. The
  credit-note record does not split tax, so the journal does not
  invent a split; the memo says so.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.accounts import system_account_id
from standfast.journal import JournalLine, locked_period, post_entry
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


def signed_line(account_id: int, amount_cents: int, memo: str | None = None) -> JournalLine:
    """Positive = debit, negative = credit, zero drops out at posting."""
    if amount_cents >= 0:
        return (account_id, amount_cents, 0, memo)
    return (account_id, 0, -amount_cents, memo)


class Candidate:
    def __init__(
        self,
        source_type: str,
        source_id: int,
        source_key: str,
        entry_date: date,
        memo: str,
        lines: list[JournalLine],
    ) -> None:
        self.source_type = source_type
        self.source_id = source_id
        self.source_key = source_key
        self.entry_date = entry_date
        self.memo = memo
        self.lines = lines


def invoice_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    ar = system_account_id(conn, "accounts_receivable")
    deposits = system_account_id(conn, "customer_deposits")
    revenue = system_account_id(conn, "hire_revenue")
    tax = system_account_id(conn, "tax_payable")
    candidates: list[Candidate] = []
    invoices = fetch_all(
        conn,
        "SELECT * FROM invoices WHERE status = 'issued'"
        " OR (status = 'void' AND issued_on IS NOT NULL) ORDER BY id",
    )
    for invoice in invoices:
        lines = [
            signed_line(ar, int(invoice["total_cents"])),
            signed_line(deposits, int(invoice["deposit_applied_cents"])),
            signed_line(revenue, -int(invoice["subtotal_cents"])),
            signed_line(tax, -int(invoice["tax_cents"])),
        ]
        if invoice["status"] == "issued":
            candidates.append(
                Candidate(
                    "invoice",
                    int(invoice["id"]),
                    f"invoice:{invoice['id']}",
                    date.fromisoformat(str(invoice["issued_on"])),
                    f"Invoice {invoice['reference']} issued",
                    lines,
                )
            )
        else:
            # Void after issue: post the original (if derivation has
            # not seen it yet) and its reversal, so the pair nets to
            # zero in the open instead of vanishing.
            candidates.append(
                Candidate(
                    "invoice",
                    int(invoice["id"]),
                    f"invoice:{invoice['id']}",
                    date.fromisoformat(str(invoice["issued_on"])),
                    f"Invoice {invoice['reference']} issued",
                    lines,
                )
            )
            reversal = [(account, credit, debit, memo) for account, debit, credit, memo in lines]
            candidates.append(
                Candidate(
                    "invoice_void",
                    int(invoice["id"]),
                    f"invoice_void:{invoice['id']}",
                    date.fromisoformat(str(invoice["voided_on"])),
                    f"Invoice {invoice['reference']} voided: {invoice['void_reason']}",
                    reversal,
                )
            )
    return candidates


def payment_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    cash = system_account_id(conn, "cash")
    ar = system_account_id(conn, "accounts_receivable")
    candidates: list[Candidate] = []
    for payment in fetch_all(
        conn,
        "SELECT p.*, i.reference AS invoice_reference FROM payments p"
        " JOIN invoices i ON i.id = p.invoice_id ORDER BY p.id",
    ):
        amount = int(payment["amount_cents"])
        candidates.append(
            Candidate(
                "payment",
                int(payment["id"]),
                f"payment:{payment['id']}",
                date.fromisoformat(str(payment["paid_on"])),
                f"Payment against invoice {payment['invoice_reference']} ({payment['method']})",
                [signed_line(cash, amount), signed_line(ar, -amount)],
            )
        )
    return candidates


def credit_note_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    revenue = system_account_id(conn, "hire_revenue")
    ar = system_account_id(conn, "accounts_receivable")
    candidates: list[Candidate] = []
    for note in fetch_all(
        conn,
        "SELECT c.*, i.reference AS invoice_reference FROM credit_notes c"
        " JOIN invoices i ON i.id = c.invoice_id ORDER BY c.id",
    ):
        amount = int(note["amount_cents"])
        candidates.append(
            Candidate(
                "credit_note",
                int(note["id"]),
                f"credit_note:{note['id']}",
                date.fromisoformat(str(note["issued_on"])),
                f"Credit note {note['reference']} against invoice"
                f" {note['invoice_reference']}: {note['reason']}"
                " (tax not split on the source record)",
                [signed_line(revenue, amount), signed_line(ar, -amount)],
            )
        )
    return candidates


def derive_candidates(conn: sqlite3.Connection) -> list[Candidate]:
    """Every derivable candidate, oldest source first per kind."""
    from standfast.journal_derive_assets import (
        depreciation_candidates,
        disposal_candidates,
        hp_candidates,
        pay_run_candidates,
        waiver_candidates,
    )

    return [
        *invoice_candidates(conn),
        *payment_candidates(conn),
        *credit_note_candidates(conn),
        *hp_candidates(conn),
        *depreciation_candidates(conn),
        *pay_run_candidates(conn),
        *disposal_candidates(conn),
        *waiver_candidates(conn),
    ]


def derive_journal(db: Database, *, actor: str, through_date: date | None = None) -> Row:
    """Post every not-yet-posted candidate up to ``through_date``.

    Idempotent: a second run posts nothing new. Blocked (locked
    period) and zero-value candidates are reported, not dropped.
    """
    actor = require_actor(actor)
    posted: dict[str, int] = {}
    blocked: list[Row] = []
    skipped_zero = 0
    already = 0
    with db.transaction() as conn:
        existing = {
            str(row["source_key"])
            for row in fetch_all(conn, "SELECT source_key FROM journal_entries")
        }
        for candidate in derive_candidates(conn):
            if through_date is not None and candidate.entry_date > through_date:
                continue
            if candidate.source_key in existing:
                already += 1
                continue
            total = sum(line[1] for line in candidate.lines)
            if total == 0:
                skipped_zero += 1
                continue
            locked = locked_period(conn, candidate.entry_date)
            if locked is not None:
                blocked.append(
                    {
                        "source_key": candidate.source_key,
                        "entry_date": candidate.entry_date.isoformat(),
                        "period_month": locked["period_month"],
                        "memo": candidate.memo,
                    }
                )
                continue
            post_entry(
                conn,
                db,
                actor=actor,
                entry_date=candidate.entry_date,
                source_type=candidate.source_type,
                source_id=candidate.source_id,
                source_key=candidate.source_key,
                memo=candidate.memo,
                lines=candidate.lines,
            )
            posted[candidate.source_type] = posted.get(candidate.source_type, 0) + 1
        db.audit(
            conn,
            actor,
            "journal.derive",
            "journal",
            None,
            {
                "posted": posted,
                "blocked": len(blocked),
                "skipped_zero": skipped_zero,
                "already_posted": already,
                "through_date": through_date.isoformat() if through_date else None,
            },
        )
    return {
        "posted": posted,
        "posted_total": sum(posted.values()),
        "already_posted": already,
        "skipped_zero": skipped_zero,
        "blocked": blocked,
    }
