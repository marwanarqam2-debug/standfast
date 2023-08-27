"""Hire-purchase lifecycle: activation, payments, completion.

Activation is the commitment point: deposit paid in full, customer
active, and every line's units available owned stock -- checked
inside the write transaction against the availability view, which
already subtracts other agreements' commitments. From then the
units are this customer's in all but title.

Payments allocate oldest instalment first. The payment that clears
the schedule completes the agreement in the same transaction:
ownership transfers and the units leave owned stock, so stock,
schedule and status can never disagree about who owns what.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.customers import customer_row
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hire_purchase import (
    PAYMENT_METHODS,
    _lines,
    _schedule,
    agreement_row,
    derived_balances,
    get_agreement,
)
from standfast.store import Database, Row, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text


def transfer_ownership(conn: sqlite3.Connection, agreement_id: int) -> None:
    """Write the agreement's units out of owned stock (title passes)."""
    for line in _lines(conn, agreement_id):
        cursor = conn.execute(
            "UPDATE components SET stock_total = stock_total - ? WHERE id = ? AND stock_total >= ?",
            (line["quantity"], line["component_id"], line["quantity"]),
        )
        if cursor.rowcount == 0:
            raise ConflictError(
                f"owned stock of {line['sku']} no longer covers this agreement",
                code="hp_stock_shortfall",
            )


def activate_agreement(db: Database, *, actor: str, agreement_id: int, activated_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "draft":
            raise StateError(
                f"only a draft agreement can activate (this is {agreement['status']})",
                code="hp_not_draft",
            )
        customer = customer_row(conn, int(agreement["customer_id"]))
        if customer["status"] != "active":
            raise ConflictError(
                f"customer is {customer['status']}; agreements need an active customer",
                code="customer_not_active",
            )
        balances = derived_balances(conn, agreement, as_of=activated_on)
        if balances["deposit_paid_cents"] < int(agreement["deposit_cents"]):
            raise ConflictError(
                f"deposit not paid in full: {balances['deposit_paid_cents']} of"
                f" {agreement['deposit_cents']} cents recorded",
                code="hp_deposit_unpaid",
            )
        for line in _lines(conn, agreement_id):
            availability = fetch_one(
                conn,
                "SELECT owned_available FROM component_availability WHERE id = ?",
                (line["component_id"],),
            )
            available = int(availability["owned_available"]) if availability else 0
            if int(line["quantity"]) > available:
                raise ConflictError(
                    f"{line['sku']}: agreement needs {line['quantity']} units but"
                    f" only {available} owned units are available",
                    code="hp_stock_unavailable",
                )
        conn.execute(
            "UPDATE hp_agreements SET status = 'active', activated_on = ? WHERE id = ?",
            (activated_on.isoformat(), agreement_id),
        )
        if int(agreement["financed_cents"]) == 0:
            # Deposit covered the cash price: title passes at once.
            transfer_ownership(conn, agreement_id)
            conn.execute(
                "UPDATE hp_agreements SET status = 'completed', completed_on = ? WHERE id = ?",
                (activated_on.isoformat(), agreement_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="hp.activate",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"activated_on": activated_on.isoformat()},
        )
    return get_agreement(db, agreement_id, as_of=activated_on)


def cancel_agreement(
    db: Database, *, actor: str, agreement_id: int, cancelled_on: date, reason: str
) -> Row:
    actor = require_actor(actor)
    reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "draft":
            raise StateError(
                f"only a draft agreement can cancel (this is {agreement['status']})",
                code="hp_not_draft",
            )
        balances = derived_balances(conn, agreement, as_of=cancelled_on)
        conn.execute(
            "UPDATE hp_agreements SET status = 'cancelled', cancelled_on = ?,"
            " cancel_reason = ? WHERE id = ?",
            (cancelled_on.isoformat(), reason, agreement_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="hp.cancel",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={
                "reason": reason,
                # Any deposit taken is refund-due; the payment rows stay
                # as the record of what must go back.
                "deposit_refund_due_cents": balances["deposit_paid_cents"],
            },
        )
    return get_agreement(db, agreement_id, as_of=cancelled_on)


def record_payment(
    db: Database,
    *,
    actor: str,
    agreement_id: int,
    kind: str,
    paid_on: date,
    amount_cents: int,
    method: str = "bank",
    reference_text: str | None = None,
    notes: str | None = None,
) -> Row:
    """Record a deposit or instalment payment, allocating oldest-first."""
    actor = require_actor(actor)
    kind = require_choice(kind, ("deposit", "instalment"), field="payment kind")
    method = require_choice(method, PAYMENT_METHODS, field="payment method")
    if amount_cents <= 0:
        raise ValidationError("payment amount must be positive", code="hp_payment_invalid")
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        balances = derived_balances(conn, agreement, as_of=paid_on)
        if kind == "deposit":
            if agreement["status"] != "draft":
                raise StateError("deposits are recorded before activation", code="hp_deposit_state")
            owed = int(agreement["deposit_cents"]) - int(balances["deposit_paid_cents"])
            if amount_cents > owed:
                raise ConflictError(
                    f"deposit overpayment refused: {owed} cents of deposit remain",
                    code="hp_overpayment",
                )
        else:
            if agreement["status"] not in ("active", "defaulted"):
                raise StateError(
                    f"instalments need an active agreement (this is {agreement['status']})",
                    code="hp_not_active",
                )
            if paid_on < date.fromisoformat(str(agreement["start_on"])):
                raise ValidationError(
                    "instalment payment predates the agreement start",
                    code="hp_payment_before_start",
                )
            if amount_cents > int(balances["remaining_cents"]):
                raise ConflictError(
                    f"overpayment refused: {balances['remaining_cents']} cents remain"
                    " on the schedule",
                    code="hp_overpayment",
                )
        conn.execute(
            "INSERT INTO hp_payments (agreement_id, kind, paid_on, amount_cents,"
            " method, reference_text, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                agreement_id,
                kind,
                paid_on.isoformat(),
                amount_cents,
                method,
                optional_text(reference_text, field="payment reference"),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        completed = False
        if kind == "instalment":
            left = amount_cents
            for row in _schedule(conn, agreement_id):
                if left == 0:
                    break
                unpaid = int(row["amount_cents"]) - int(row["paid_cents"])
                applied = min(unpaid, left)
                if applied:
                    conn.execute(
                        "UPDATE hp_schedule SET paid_cents = paid_cents + ? WHERE id = ?",
                        (applied, row["id"]),
                    )
                    left -= applied
            remaining = int(balances["remaining_cents"]) - amount_cents
            if remaining == 0:
                transfer_ownership(conn, agreement_id)
                conn.execute(
                    "UPDATE hp_agreements SET status = 'completed', completed_on = ? WHERE id = ?",
                    (paid_on.isoformat(), agreement_id),
                )
                completed = True
        db.audit(
            conn,
            actor=actor,
            action=f"hp.payment.{kind}",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={
                "amount_cents": amount_cents,
                "paid_on": paid_on.isoformat(),
                "completed": completed,
            },
        )
    return get_agreement(db, agreement_id, as_of=paid_on)


def arrears_detail(conn: sqlite3.Connection, agreement: Row, *, as_of: date) -> Row:
    """Overdue instalments, oldest age and ageing bucket as of a date."""
    overdue = [
        row
        for row in _schedule(conn, int(agreement["id"]))
        if date.fromisoformat(str(row["due_on"])) <= as_of
        and int(row["paid_cents"]) < int(row["amount_cents"])
    ]
    arrears = sum(int(row["amount_cents"]) - int(row["paid_cents"]) for row in overdue)
    oldest_days = (as_of - date.fromisoformat(str(overdue[0]["due_on"]))).days if overdue else 0
    if arrears == 0:
        bucket = "current"
    elif oldest_days <= 30:
        bucket = "1-30"
    elif oldest_days <= 60:
        bucket = "31-60"
    elif oldest_days <= 90:
        bucket = "61-90"
    else:
        bucket = "90+"
    return {
        "arrears_cents": arrears,
        "overdue_instalments": len(overdue),
        "oldest_overdue_days": oldest_days,
        "ageing_bucket": bucket,
    }


def mark_defaulted(
    db: Database,
    *,
    actor: str,
    agreement_id: int,
    as_of: date,
    reason: str,
    grace_days: int = 0,
) -> Row:
    """Active -> defaulted, only when genuinely in arrears past grace."""
    actor = require_actor(actor)
    reason = require_text(reason, field="default reason")
    if grace_days < 0:
        raise ValidationError("grace days must not be negative", code="hp_grace_invalid")
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "active":
            raise StateError(
                f"only an active agreement can default (this is {agreement['status']})",
                code="hp_not_active",
            )
        detail = arrears_detail(conn, agreement, as_of=as_of)
        if detail["arrears_cents"] == 0 or int(detail["oldest_overdue_days"]) <= grace_days:
            raise ConflictError(
                "agreement is not in arrears beyond the grace period",
                code="hp_not_in_arrears",
            )
        conn.execute(
            "UPDATE hp_agreements SET status = 'defaulted', defaulted_on = ?,"
            " default_reason = ? WHERE id = ?",
            (as_of.isoformat(), reason, agreement_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="hp.default",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"reason": reason, **detail},
        )
    return get_agreement(db, agreement_id, as_of=as_of)


def reinstate_agreement(db: Database, *, actor: str, agreement_id: int, as_of: date) -> Row:
    """Defaulted -> active once arrears are fully cleared."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "defaulted":
            raise StateError(
                f"only a defaulted agreement can reinstate (this is {agreement['status']})",
                code="hp_not_defaulted",
            )
        detail = arrears_detail(conn, agreement, as_of=as_of)
        if detail["arrears_cents"] > 0:
            raise ConflictError(
                f"arrears of {detail['arrears_cents']} cents remain; "
                "reinstatement needs them cleared",
                code="hp_arrears_outstanding",
            )
        # defaulted_on/reason stay as the last default's record; the
        # audit trail holds the full sequence.
        conn.execute(
            "UPDATE hp_agreements SET status = 'active' WHERE id = ?",
            (agreement_id,),
        )
        db.audit(
            conn,
            actor=actor,
            action="hp.reinstate",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"as_of": as_of.isoformat()},
        )
    return get_agreement(db, agreement_id, as_of=as_of)
