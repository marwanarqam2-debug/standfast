"""Subcontractor invoices and the three-way match.

Payment needs three facts to agree: the price agreed on the work
order, a signed-off completion, and the amount invoiced. Matching
records the variance in cents; anything beyond the stated
tolerance, or work not signed off, disputes the invoice instead
of quietly approving it. Approval is segregated from receipt.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.subcontractor_work import _work_order_row
from standfast.validate import require_actor, require_choice, require_text

SUB_INVOICE_STATUSES = ("received", "matched", "disputed", "approved", "paid", "rejected")


def _invoice_row(conn: sqlite3.Connection, invoice_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT i.*, s.name AS subcontractor_name,"
        " w.reference AS work_order_reference, w.agreed_price_cents,"
        " w.status AS work_order_status, w.signed_off_by"
        " FROM subcontractor_invoices i"
        " JOIN subcontractors s ON s.id = i.subcontractor_id"
        " JOIN subcontractor_work_orders w ON w.id = i.work_order_id"
        " WHERE i.id = ?",
        (invoice_id,),
    )
    if row is None:
        raise NotFoundError(
            f"subcontractor invoice {invoice_id} does not exist",
            code="subcontractor_invoice_not_found",
        )
    return row


def receive_invoice(
    db: Database,
    *,
    actor: str,
    work_order_id: int,
    their_reference: str,
    amount_cents: int,
    received_on: date,
    due_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_reference = require_text(their_reference, field="their reference", max_length=100)
    require_non_negative_cents(amount_cents, field="invoice amount")
    if amount_cents == 0:
        raise ValidationError("invoice amount must be positive", code="sub_invoice_amount_invalid")
    if due_on < received_on:
        raise ValidationError("due date cannot precede receipt", code="sub_invoice_dates_invalid")
    with db.transaction() as conn:
        order = _work_order_row(conn, work_order_id)
        if order["status"] == "cancelled":
            raise StateError(
                f"{order['reference']} is cancelled; its invoice cannot be received",
                code="sub_invoice_order_cancelled",
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM subcontractor_invoices WHERE work_order_id = ?",
            (work_order_id,),
        )
        if existing is not None:
            raise ConflictError(
                f"{order['reference']} already has invoice {existing['id']};"
                " one invoice per work order",
                code="sub_invoice_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO subcontractor_invoices (reference, work_order_id,"
            " subcontractor_id, their_reference, amount_cents, received_on, due_on,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                work_order_id,
                int(order["subcontractor_id"]),
                clean_reference,
                amount_cents,
                received_on.isoformat(),
                due_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        invoice_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "subcontractor_invoices", invoice_id, "SIN")
        db.audit(
            conn,
            actor=actor,
            action="sub_invoice.receive",
            entity_type="subcontractor_invoice",
            entity_id=invoice_id,
            detail={
                "reference": reference,
                "work_order_id": work_order_id,
                "amount_cents": amount_cents,
            },
        )
        return _invoice_row(conn, invoice_id)


def get_invoice(db: Database, invoice_id: int) -> Row:
    with db.read() as conn:
        return _invoice_row(conn, invoice_id)


def list_invoices(
    db: Database, *, status: str | None = None, subcontractor_id: int | None = None
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("i.status = ?")
        params.append(require_choice(status, SUB_INVOICE_STATUSES, field="status"))
    if subcontractor_id is not None:
        clauses.append("i.subcontractor_id = ?")
        params.append(subcontractor_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT i.*, s.name AS subcontractor_name,"  # noqa: S608  # noqa: S608
            " w.reference AS work_order_reference, w.agreed_price_cents"
            " FROM subcontractor_invoices i"
            " JOIN subcontractors s ON s.id = i.subcontractor_id"
            f" JOIN subcontractor_work_orders w ON w.id = i.work_order_id{where}"
            " ORDER BY i.due_on, i.id",
            tuple(params),
        )


def match_invoice(db: Database, *, actor: str, invoice_id: int, tolerance_cents: int = 0) -> Row:
    """Three-way match: agreed price, signed completion, invoiced amount."""
    actor = require_actor(actor)
    require_non_negative_cents(tolerance_cents, field="tolerance")
    with db.transaction() as conn:
        invoice = _invoice_row(conn, invoice_id)
        if invoice["status"] not in ("received", "disputed"):
            raise StateError(
                f"{invoice['reference']} is {invoice['status']}; only a received"
                " or disputed invoice can be matched",
                code="sub_invoice_state_invalid",
            )
        variance = int(invoice["amount_cents"]) - int(invoice["agreed_price_cents"])
        if invoice["work_order_status"] != "completed":
            status, reason = (
                "disputed",
                (
                    f"work order {invoice['work_order_reference']} is"
                    f" {invoice['work_order_status']}, not signed off"
                ),
            )
        elif abs(variance) > tolerance_cents:
            status, reason = (
                "disputed",
                (
                    f"invoiced {invoice['amount_cents']} against agreed"
                    f" {invoice['agreed_price_cents']}: variance {variance} cents"
                    f" beyond tolerance {tolerance_cents}"
                ),
            )
        else:
            status, reason = "matched", None
        conn.execute(
            "UPDATE subcontractor_invoices SET status = ?, match_variance_cents = ?,"
            " dispute_reason = ? WHERE id = ?",
            (status, variance, reason, invoice_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="sub_invoice.match",
            entity_type="subcontractor_invoice",
            entity_id=invoice_id,
            detail={
                "reference": invoice["reference"],
                "status": status,
                "variance_cents": variance,
                "tolerance_cents": tolerance_cents,
            },
        )
        return _invoice_row(conn, invoice_id)


def approve_invoice(db: Database, *, actor: str, invoice_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        invoice = _invoice_row(conn, invoice_id)
        if invoice["status"] != "matched":
            raise StateError(
                f"{invoice['reference']} is {invoice['status']}; only a matched"
                " invoice can be approved for payment",
                code="sub_invoice_state_invalid",
            )
        if actor == invoice["created_by"]:
            raise StateError(
                f"{invoice['reference']} was received by {actor}; payment must be"
                " approved by someone else",
                code="sub_invoice_segregation",
            )
        conn.execute(
            "UPDATE subcontractor_invoices SET status = 'approved', approved_by = ?,"
            " approved_at = ? WHERE id = ?",
            (actor, db.now_iso(), invoice_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="sub_invoice.approve",
            entity_type="subcontractor_invoice",
            entity_id=invoice_id,
            detail={"reference": invoice["reference"]},
        )
        return _invoice_row(conn, invoice_id)


def pay_invoice(db: Database, *, actor: str, invoice_id: int, paid_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        invoice = _invoice_row(conn, invoice_id)
        if invoice["status"] != "approved":
            raise StateError(
                f"{invoice['reference']} is {invoice['status']}; only an approved"
                " invoice can be paid",
                code="sub_invoice_state_invalid",
            )
        if paid_on.isoformat() < str(invoice["received_on"]):
            raise ValidationError(
                "payment cannot predate receipt", code="sub_invoice_dates_invalid"
            )
        conn.execute(
            "UPDATE subcontractor_invoices SET status = 'paid', paid_on = ? WHERE id = ?",
            (paid_on.isoformat(), invoice_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="sub_invoice.pay",
            entity_type="subcontractor_invoice",
            entity_id=invoice_id,
            detail={"reference": invoice["reference"], "amount_cents": invoice["amount_cents"]},
        )
        return _invoice_row(conn, invoice_id)


def reject_invoice(db: Database, *, actor: str, invoice_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="rejection reason")
    with db.transaction() as conn:
        invoice = _invoice_row(conn, invoice_id)
        if invoice["status"] in ("approved", "paid", "rejected"):
            raise StateError(
                f"{invoice['reference']} is {invoice['status']}; it cannot be rejected now",
                code="sub_invoice_state_invalid",
            )
        conn.execute(
            "UPDATE subcontractor_invoices SET status = 'rejected',"
            " rejection_reason = ? WHERE id = ?",
            (clean_reason, invoice_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="sub_invoice.reject",
            entity_type="subcontractor_invoice",
            entity_id=invoice_id,
            detail={"reference": invoice["reference"], "reason": clean_reason},
        )
        return _invoice_row(conn, invoice_id)
