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

from standfast.errors import ValidationError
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
