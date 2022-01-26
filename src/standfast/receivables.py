"""Receivables: what customers owe, and how long they have owed it.

The read side of invoicing. Balances are always derived from invoice
totals minus payments and credit notes -- there is no stored balance
to drift -- and void invoices owe nothing while drafts are not yet
owed. Only positive balances count towards credit exposure: a refund
due on one invoice does not create headroom to run up debt on another.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import NotFoundError, ValidationError
from standfast.invoicing import INVOICE_STATUSES, enrich_invoice, invoice_lines, load_invoice
from standfast.store import Database, Row, fetch_all, fetch_one


def get_invoice(db: Database, invoice_id: int, *, as_of: date | None = None) -> Row:
    """One invoice with lines, payments and credit notes."""
    with db.read() as conn:
        invoice = load_invoice(conn, invoice_id, as_of=as_of)
        invoice["lines"] = invoice_lines(conn, invoice_id)
        invoice["payments"] = fetch_all(
            conn, "SELECT * FROM payments WHERE invoice_id = ? ORDER BY paid_on, id", (invoice_id,)
        )
        invoice["credit_notes"] = fetch_all(
            conn,
            "SELECT * FROM credit_notes WHERE invoice_id = ? ORDER BY issued_on, id",
            (invoice_id,),
        )
    return invoice


def list_invoices(
    db: Database,
    *,
    customer_id: int | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    """Invoices in reference order, optionally filtered by derived status."""
    if status is not None and status not in INVOICE_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(INVOICE_STATUSES)}", code="status_invalid"
        )
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT i.*, c.name AS customer_name, h.reference AS hire_reference,"
            " (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
            "  WHERE p.invoice_id = i.id) AS paid_sum,"
            " (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
            "  WHERE cn.invoice_id = i.id) AS credited_sum"
            " FROM invoices i JOIN customers c ON c.id = i.customer_id"
            " LEFT JOIN hires h ON h.id = i.hire_id"
            " WHERE (? IS NULL OR i.customer_id = ?) ORDER BY i.id",
            (customer_id, customer_id),
        )
    invoices = [
        enrich_invoice(
            row,
            paid_cents=int(row.pop("paid_sum")),
            credited_cents=int(row.pop("credited_sum")),
            as_of=effective,
        )
        for row in rows
    ]
    if status is not None:
        invoices = [invoice for invoice in invoices if invoice["status"] == status]
    return invoices


def outstanding_balance_cents(conn: sqlite3.Connection, customer_id: int) -> int:
    """What a customer still owes on issued invoices, for credit checks.

    Only positive balances count: a refund due on one invoice does not
    create headroom to run up debt on another, and drafts are not yet
    owed. Void invoices owe nothing by definition.
    """
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(MAX(balance, 0)), 0) AS outstanding FROM ("
        " SELECT i.total_cents"
        "   - (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
        "      WHERE p.invoice_id = i.id)"
        "   - (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
        "      WHERE cn.invoice_id = i.id) AS balance"
        " FROM invoices i WHERE i.customer_id = ? AND i.status = 'issued')",
        (customer_id,),
    )
    assert row is not None
    return int(row["outstanding"])


#: Ageing buckets by days past the due date; ``current`` is not yet due.
AGEING_BUCKETS = ("current", "1-30", "31-60", "61-90", "90+")


def _ageing_bucket(days_overdue: int) -> str:
    if days_overdue <= 0:
        return "current"
    if days_overdue <= 30:
        return "1-30"
    if days_overdue <= 60:
        return "31-60"
    if days_overdue <= 90:
        return "61-90"
    return "90+"


def _require_customer(db: Database, customer_id: int) -> Row:
    with db.read() as conn:
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if row is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    return row


def _open_invoices(db: Database, *, as_of: date, customer_id: int | None) -> list[Row]:
    """Issued invoices with money still owed, oldest due date first."""
    invoices = [
        invoice
        for invoice in list_invoices(db, customer_id=customer_id, as_of=as_of)
        if invoice["lifecycle_status"] == "issued" and int(invoice["balance_cents"]) > 0
    ]
    for invoice in invoices:
        due = date.fromisoformat(str(invoice["due_on"]))
        invoice["days_overdue"] = (as_of - due).days
        invoice["ageing_bucket"] = _ageing_bucket(invoice["days_overdue"])
    invoices.sort(key=lambda invoice: (str(invoice["due_on"]), int(invoice["id"])))
    return invoices


def overdue_invoices(
    db: Database, *, as_of: date | None = None, customer_id: int | None = None
) -> list[Row]:
    """Issued, unpaid invoices past their due date, most overdue first.

    An invoice due today is not overdue; it becomes overdue tomorrow.
    Part-paid invoices appear with their remaining balance and
    ``payment_state`` so chasing can acknowledge what has been paid.
    """
    if customer_id is not None:
        _require_customer(db, customer_id)
    effective = as_of or date.today()
    return [
        invoice
        for invoice in _open_invoices(db, as_of=effective, customer_id=customer_id)
        if int(invoice["days_overdue"]) > 0
    ]


def ageing_report(
    db: Database, *, as_of: date | None = None, customer_id: int | None = None
) -> Row:
    """Open balances bucketed by how far past due they are.

    Buckets are ``current`` (due today or later), ``1-30``, ``31-60``,
    ``61-90`` and ``90+`` days overdue, boundaries inclusive at the top
    of each bucket: 30 days overdue is ``1-30``, 31 is ``31-60``.
    Drafts, void invoices and settled invoices carry no open balance
    and appear in no bucket.
    """
    if customer_id is not None:
        _require_customer(db, customer_id)
    effective = as_of or date.today()
    invoices = _open_invoices(db, as_of=effective, customer_id=customer_id)
    buckets = []
    for bucket in AGEING_BUCKETS:
        members = [invoice for invoice in invoices if invoice["ageing_bucket"] == bucket]
        buckets.append(
            {
                "bucket": bucket,
                "invoice_count": len(members),
                "balance_cents": sum(int(invoice["balance_cents"]) for invoice in members),
            }
        )
    return {
        "as_of": effective.isoformat(),
        "customer_id": customer_id,
        "buckets": buckets,
        "invoice_count": len(invoices),
        "total_balance_cents": sum(int(invoice["balance_cents"]) for invoice in invoices),
        "invoices": invoices,
    }


def customer_statement(db: Database, customer_id: int, *, as_of: date | None = None) -> Row:
    """A customer's account: invoices, payments, credits, running balance.

    Only issued invoices appear -- drafts are not yet owed and void
    invoices never were -- in date order with a running balance, so
    the statement can be sent to the customer as-is. The balance is
    algebraic: an invoice whose deposit exceeded its charges shows as
    a negative entry, a refund due. With ``as_of``, entries after that
    date are excluded, giving the account as it stood then.
    """
    customer = _require_customer(db, customer_id)
    cutoff = as_of.isoformat() if as_of is not None else None
    with db.read() as conn:
        invoices = fetch_all(
            conn,
            "SELECT * FROM invoices WHERE customer_id = ? AND status = 'issued'"
            " AND (? IS NULL OR issued_on <= ?) ORDER BY issued_on, id",
            (customer_id, cutoff, cutoff),
        )
        payments = fetch_all(
            conn,
            "SELECT p.*, i.reference AS invoice_reference FROM payments p"
            " JOIN invoices i ON i.id = p.invoice_id"
            " WHERE i.customer_id = ? AND (? IS NULL OR p.paid_on <= ?)"
            " ORDER BY p.paid_on, p.id",
            (customer_id, cutoff, cutoff),
        )
        credit_notes = fetch_all(
            conn,
            "SELECT cn.*, i.reference AS invoice_reference FROM credit_notes cn"
            " JOIN invoices i ON i.id = cn.invoice_id"
            " WHERE i.customer_id = ? AND (? IS NULL OR cn.issued_on <= ?)"
            " ORDER BY cn.issued_on, cn.id",
            (customer_id, cutoff, cutoff),
        )
    entries: list[Row] = []
    for invoice in invoices:
        entries.append(
            {
                "date": invoice["issued_on"],
                "kind": "invoice",
                "reference": invoice["reference"],
                "invoice_reference": invoice["reference"],
                "debit_cents": int(invoice["total_cents"]),
                "credit_cents": 0,
                "_sort_id": int(invoice["id"]),
            }
        )
    for credit_note in credit_notes:
        entries.append(
            {
                "date": credit_note["issued_on"],
                "kind": "credit_note",
                "reference": credit_note["reference"],
                "invoice_reference": credit_note["invoice_reference"],
                "debit_cents": 0,
                "credit_cents": int(credit_note["amount_cents"]),
                "_sort_id": int(credit_note["id"]),
            }
        )
    for payment in payments:
        entries.append(
            {
                "date": payment["paid_on"],
                "kind": "payment",
                "reference": payment["reference"],
                "invoice_reference": payment["invoice_reference"],
                "method": payment["method"],
                "debit_cents": 0,
                "credit_cents": int(payment["amount_cents"]),
                "_sort_id": int(payment["id"]),
            }
        )
    kind_order = {"invoice": 0, "credit_note": 1, "payment": 2}
    entries.sort(
        key=lambda entry: (
            str(entry["date"]),
            kind_order[str(entry["kind"])],
            int(entry["_sort_id"]),
        )
    )
    running = 0
    for entry in entries:
        running += int(entry["debit_cents"]) - int(entry["credit_cents"])
        entry["running_balance_cents"] = running
        del entry["_sort_id"]
    total_invoiced = sum(int(invoice["total_cents"]) for invoice in invoices)
    total_paid = sum(int(payment["amount_cents"]) for payment in payments)
    total_credited = sum(int(note["amount_cents"]) for note in credit_notes)
    settled: dict[int, int] = {}
    for payment in payments:
        settled[int(payment["invoice_id"])] = settled.get(int(payment["invoice_id"]), 0) + int(
            payment["amount_cents"]
        )
    for note in credit_notes:
        settled[int(note["invoice_id"])] = settled.get(int(note["invoice_id"]), 0) + int(
            note["amount_cents"]
        )
    open_invoices = [
        invoice
        for invoice in invoices
        if int(invoice["total_cents"]) - settled.get(int(invoice["id"]), 0) > 0
    ]
    return {
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "as_of": cutoff,
        "entries": entries,
        "total_invoiced_cents": total_invoiced,
        "total_paid_cents": total_paid,
        "total_credited_cents": total_credited,
        "balance_cents": total_invoiced - total_paid - total_credited,
        "open_invoice_count": len(open_invoices),
    }
