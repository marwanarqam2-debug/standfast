"""Invoices: raising, issuing and voiding what a hire actually costs.

Design decisions, made explicitly because money is where disputes start:

* **Stored lifecycle, derived status.** The database stores only
  ``draft`` / ``issued`` / ``void``. The status a reader sees --
  ``draft``, ``issued``, ``part_paid``, ``paid``, ``overdue``, ``void``
  -- is derived from the total, payments, credit notes and due date, so
  it can never disagree with the money. ``overdue`` outranks
  ``part_paid`` (chasing matters more than bookkeeping), but the
  underlying ``payment_state`` is always reported alongside it.
* **Tax on the subtotal, rounded half up.** Tax is charged once on the
  invoice subtotal at ``tax_rate_basis_points`` (2000 = 20%), rounded
  half up to the nearest cent. Rounding per line would make the tax
  depend on how the same charges happen to be split across lines;
  rounding on the subtotal makes splitting a line tax-neutral.
* **Deposit is a credit against the gross total, not a discount.** Hire,
  damage and loss charges are taxed in full; the deposit held is then
  applied after tax, because a deposit is security, not consideration.
  If the deposit exceeds charges plus tax the total is negative: that
  is a refund due to the customer, shown as a negative balance rather
  than silently capped at zero.
* **One live invoice per hire.** A hire with a draft or issued invoice
  cannot be invoiced again -- that is how damage gets charged twice.
  Void the first invoice (with a reason) to re-raise it.
* **Issuing locks the lines.** Corrections after issue are credit
  notes (see :mod:`standfast.payments`), never edits, so the
  document the customer received always matches the database.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.billing import tax_cents
from standfast.contracts import contract_row
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_payment_terms_days,
    require_positive_int,
    require_tax_rate_basis_points,
    require_text,
)

#: Every status a reader can see; only draft/issued/void are stored.
INVOICE_STATUSES = ("draft", "issued", "part_paid", "paid", "overdue", "void")
LINE_KINDS = ("hire", "damage", "loss", "transport", "manual")
#: Kinds a person may add by hand; hire/damage/loss only come from a hire.
MANUAL_LINE_KINDS = ("transport", "manual")
_BILLABLE_HIRE_STATUSES = ("reserved", "on_hire", "off_hired", "closed")


def _invoice_row(conn: sqlite3.Connection, invoice_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT i.*, c.name AS customer_name, h.reference AS hire_reference"
        " FROM invoices i JOIN customers c ON c.id = i.customer_id"
        " LEFT JOIN hires h ON h.id = i.hire_id WHERE i.id = ?",
        (invoice_id,),
    )
    if row is None:
        raise NotFoundError(f"invoice {invoice_id} does not exist", code="invoice_not_found")
    return row


def invoice_lines(conn: sqlite3.Connection, invoice_id: int) -> list[Row]:
    return fetch_all(
        conn, "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY id", (invoice_id,)
    )


def _paid_and_credited(conn: sqlite3.Connection, invoice_id: int) -> tuple[int, int]:
    row = fetch_one(
        conn,
        "SELECT (SELECT COALESCE(SUM(amount_cents), 0) FROM payments"
        "        WHERE invoice_id = ?) AS paid,"
        "       (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes"
        "        WHERE invoice_id = ?) AS credited",
        (invoice_id, invoice_id),
    )
    assert row is not None
    return int(row["paid"]), int(row["credited"])


def enrich_invoice(row: Row, *, paid_cents: int, credited_cents: int, as_of: date) -> Row:
    """Add derived status, payment state and balance to an invoice row."""
    lifecycle = str(row["status"])
    total = int(row["total_cents"])
    balance = 0 if lifecycle == "void" else total - paid_cents - credited_cents
    is_overdue = (
        lifecycle == "issued"
        and balance > 0
        and row["due_on"] is not None
        and date.fromisoformat(str(row["due_on"])) < as_of
    )
    if lifecycle in ("draft", "void"):
        status, payment_state = lifecycle, "none"
    elif balance <= 0:
        status, payment_state = "paid", "paid"
    elif paid_cents + credited_cents > 0:
        status, payment_state = "part_paid", "part_paid"
    else:
        status, payment_state = "issued", "unpaid"
    if is_overdue:
        status = "overdue"
    row.update(
        lifecycle_status=lifecycle,
        status=status,
        payment_state=payment_state,
        is_overdue=is_overdue,
        paid_cents=paid_cents,
        credited_cents=credited_cents,
        balance_cents=balance,
    )
    return row


def load_invoice(conn: sqlite3.Connection, invoice_id: int, *, as_of: date | None = None) -> Row:
    """One invoice with derived status; shared with receivables."""
    row = _invoice_row(conn, invoice_id)
    paid, credited = _paid_and_credited(conn, invoice_id)
    return enrich_invoice(
        row, paid_cents=paid, credited_cents=credited, as_of=as_of or date.today()
    )


def recompute_invoice_totals(conn: sqlite3.Connection, invoice_id: int) -> None:
    """Re-derive subtotal/tax/total from the lines, inside the caller's tx."""
    row = fetch_one(conn, "SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    assert row is not None
    subtotal_row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(amount_cents), 0) AS subtotal FROM invoice_lines WHERE invoice_id = ?",
        (invoice_id,),
    )
    assert subtotal_row is not None
    subtotal = int(subtotal_row["subtotal"])
    tax = tax_cents(subtotal, int(row["tax_rate_basis_points"]))
    total = subtotal + tax - int(row["deposit_applied_cents"])
    conn.execute(
        "UPDATE invoices SET subtotal_cents = ?, tax_cents = ?, total_cents = ? WHERE id = ?",
        (subtotal, tax, total, invoice_id),
    )


def check_hire_billable(conn: sqlite3.Connection, hire_id: int) -> Row:
    hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
    if hire is None:
        raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
    if hire["status"] not in _BILLABLE_HIRE_STATUSES:
        raise StateError(
            f"hire {hire['reference']} is {hire['status']} and cannot be invoiced",
            code="invoice_hire_not_billable",
        )
    live = fetch_one(
        conn,
        "SELECT reference FROM invoices WHERE hire_id = ? AND status != 'void' ORDER BY id",
        (hire_id,),
    )
    if live is not None:
        raise ConflictError(
            f"hire {hire['reference']} already has live invoice {live['reference']};"
            " void it before re-invoicing",
            code="invoice_hire_already_invoiced",
        )
    return hire


def insert_invoice_draft(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    customer_id: int,
    hire_id: int | None,
    tax_rate_basis_points: int,
    payment_terms_days: int,
    deposit_applied_cents: int,
    notes: str | None,
    contract_id: int | None = None,
) -> int:
    cursor = conn.execute(
        "INSERT INTO invoices (reference, customer_id, hire_id, payment_terms_days,"
        " tax_rate_basis_points, deposit_applied_cents, total_cents, notes,"
        " created_by, created_at, contract_id)"
        " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            customer_id,
            hire_id,
            payment_terms_days,
            tax_rate_basis_points,
            deposit_applied_cents,
            -deposit_applied_cents,
            optional_text(notes, field="notes"),
            actor,
            db.now_iso(),
            contract_id,
        ),
    )
    invoice_id = int(cursor.lastrowid or 0)
    conn.execute(
        "UPDATE invoices SET reference = ? WHERE id = ?", (f"INV-{invoice_id:06d}", invoice_id)
    )
    return invoice_id


def customer_row(conn: sqlite3.Connection, customer_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if row is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    return row


def create_invoice(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    hire_id: int | None = None,
    tax_rate_basis_points: int = 0,
    payment_terms_days: int | None = None,
    notes: str | None = None,
    contract_id: int | None = None,
) -> Row:
    """Create a draft invoice; add lines, then issue it.

    Payment terms default to the customer's terms and are snapshotted
    onto the invoice, so changing a customer's terms later never moves
    the due date of an invoice already raised. Invoicing a customer who
    is on hold is allowed: the hold stops new hires, not billing for
    work already done.
    """
    actor = require_actor(actor)
    require_tax_rate_basis_points(tax_rate_basis_points)
    if payment_terms_days is not None:
        require_payment_terms_days(payment_terms_days)
    with db.transaction() as conn:
        customer = customer_row(conn, customer_id)
        if hire_id is not None:
            hire = check_hire_billable(conn, hire_id)
            if int(hire["customer_id"]) != customer_id:
                raise ValidationError(
                    f"hire {hire['reference']} belongs to customer {hire['customer_id']},"
                    f" not customer {customer_id}",
                    code="invoice_hire_customer_mismatch",
                )
        if contract_id is not None:
            contract = contract_row(conn, contract_id)
            if int(contract["customer_id"]) != customer_id:
                raise ValidationError(
                    f"contract {contract['reference']} belongs to customer "
                    f"{contract['customer_id']}, not customer {customer_id}",
                    code="contract_customer_mismatch",
                )
        terms = (
            payment_terms_days
            if payment_terms_days is not None
            else int(customer["payment_terms_days"])
        )
        invoice_id = insert_invoice_draft(
            db,
            conn,
            actor=actor,
            customer_id=customer_id,
            hire_id=hire_id,
            tax_rate_basis_points=tax_rate_basis_points,
            payment_terms_days=terms,
            deposit_applied_cents=0,
            notes=notes,
            contract_id=contract_id,
        )
        invoice = load_invoice(conn, invoice_id)
        db.audit(
            conn,
            actor=actor,
            action="invoice.create",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={"reference": invoice["reference"], "customer_id": customer_id},
        )
        invoice["lines"] = []
        return invoice


def insert_invoice_line(
    db: Database,
    conn: sqlite3.Connection,
    *,
    invoice_id: int,
    hire_line_id: int | None,
    kind: str,
    description: str,
    quantity: int,
    weeks: int,
    unit_price_cents: int,
) -> int:
    cursor = conn.execute(
        "INSERT INTO invoice_lines (invoice_id, hire_line_id, kind, description,"
        " quantity, weeks, unit_price_cents, amount_cents, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            invoice_id,
            hire_line_id,
            kind,
            description,
            quantity,
            weeks,
            unit_price_cents,
            quantity * weeks * unit_price_cents,
            db.now_iso(),
        ),
    )
    return int(cursor.lastrowid or 0)


def _draft_invoice(conn: sqlite3.Connection, invoice_id: int) -> Row:
    row = _invoice_row(conn, invoice_id)
    if row["status"] != "draft":
        raise StateError(
            f"invoice {row['reference']} is {row['status']}; its lines are locked",
            code="invoice_lines_locked",
        )
    return row


def add_invoice_line(
    db: Database,
    *,
    actor: str,
    invoice_id: int,
    description: str,
    quantity: int,
    unit_price_cents: int,
    kind: str = "manual",
    weeks: int = 1,
) -> Row:
    """Add a manual or transport line to a draft invoice."""
    actor = require_actor(actor)
    clean_description = require_text(description, field="line description")
    require_positive_int(quantity, field="quantity")
    require_positive_int(weeks, field="weeks")
    require_non_negative_cents(unit_price_cents, field="unit price")
    if kind not in MANUAL_LINE_KINDS:
        raise ValidationError(
            f"line kind must be one of {', '.join(MANUAL_LINE_KINDS)} when added by hand: {kind!r}",
            code="invoice_line_kind_invalid",
        )
    with db.transaction() as conn:
        _draft_invoice(conn, invoice_id)
        line_id = insert_invoice_line(
            db,
            conn,
            invoice_id=invoice_id,
            hire_line_id=None,
            kind=kind,
            description=clean_description,
            quantity=quantity,
            weeks=weeks,
            unit_price_cents=unit_price_cents,
        )
        recompute_invoice_totals(conn, invoice_id)
        invoice = load_invoice(conn, invoice_id)
        db.audit(
            conn,
            actor=actor,
            action="invoice.line_add",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={"line_id": line_id, "kind": kind, "description": clean_description},
        )
        invoice["lines"] = invoice_lines(conn, invoice_id)
        return invoice


def remove_invoice_line(db: Database, *, actor: str, invoice_id: int, line_id: int) -> Row:
    """Remove a line from a draft invoice; issued lines are locked."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        _draft_invoice(conn, invoice_id)
        cursor = conn.execute(
            "DELETE FROM invoice_lines WHERE id = ? AND invoice_id = ?", (line_id, invoice_id)
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"invoice {invoice_id} has no line {line_id}", code="invoice_line_not_found"
            )
        recompute_invoice_totals(conn, invoice_id)
        invoice = load_invoice(conn, invoice_id)
        db.audit(
            conn,
            actor=actor,
            action="invoice.line_remove",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={"line_id": line_id},
        )
        invoice["lines"] = invoice_lines(conn, invoice_id)
        return invoice


def issue_invoice(
    db: Database, *, actor: str, invoice_id: int, issued_on: date | None = None
) -> Row:
    """Issue a draft invoice: lines lock, due date is set from its terms."""
    actor = require_actor(actor)
    issued = issued_on or date.today()
    with db.transaction() as conn:
        row = _invoice_row(conn, invoice_id)
        if row["status"] != "draft":
            raise StateError(
                f"invoice {row['reference']} is {row['status']} and cannot be issued",
                code="invoice_transition_invalid",
            )
        if not invoice_lines(conn, invoice_id):
            raise ValidationError(
                f"invoice {row['reference']} has no lines to issue", code="invoice_no_lines"
            )
        recompute_invoice_totals(conn, invoice_id)
        due = issued + timedelta(days=int(row["payment_terms_days"]))
        conn.execute(
            "UPDATE invoices SET status = 'issued', issued_on = ?, due_on = ? WHERE id = ?",
            (issued.isoformat(), due.isoformat(), invoice_id),
        )
        invoice = load_invoice(conn, invoice_id, as_of=issued)
        db.audit(
            conn,
            actor=actor,
            action="invoice.issue",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={
                "reference": invoice["reference"],
                "issued_on": issued.isoformat(),
                "due_on": due.isoformat(),
                "total_cents": invoice["total_cents"],
            },
        )
        invoice["lines"] = invoice_lines(conn, invoice_id)
        return invoice


def void_invoice(
    db: Database,
    *,
    actor: str,
    invoice_id: int,
    reason: str,
    voided_on: date | None = None,
) -> Row:
    """Void a draft, or an issued invoice nobody has paid against.

    Once money or credit has been applied the invoice is part of the
    customer's payment history and must be corrected with a credit
    note, not erased by voiding.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="void reason")
    voided = voided_on or date.today()
    with db.transaction() as conn:
        row = _invoice_row(conn, invoice_id)
        if row["status"] == "void":
            raise StateError(
                f"invoice {row['reference']} is already void",
                code="invoice_transition_invalid",
            )
        paid, credited = _paid_and_credited(conn, invoice_id)
        if paid or credited:
            raise StateError(
                f"invoice {row['reference']} has payments or credit notes against it;"
                " raise a credit note instead of voiding",
                code="invoice_void_has_payments",
            )
        conn.execute(
            "UPDATE invoices SET status = 'void', void_reason = ?, voided_on = ? WHERE id = ?",
            (clean_reason, voided.isoformat(), invoice_id),
        )
        invoice = load_invoice(conn, invoice_id, as_of=voided)
        db.audit(
            conn,
            actor=actor,
            action="invoice.void",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={"reference": invoice["reference"], "reason": clean_reason},
        )
        invoice["lines"] = invoice_lines(conn, invoice_id)
        return invoice
