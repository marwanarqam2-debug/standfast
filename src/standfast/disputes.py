"""Customer disputes: contested amounts, evidence, segregated resolution.

Opening a dispute pins an exact amount: against an issued
invoice it may not exceed the live balance, and the customer is
derived from the invoice or hire -- a dispute cannot be filed
against the wrong account. While a dispute is open or under
review, dunning for its invoice pauses (see
:mod:`standfast.notification_generators`).

Resolution is segregated: the opener cannot resolve their own
dispute. Credit and write-off both issue a credit note for the
disputed amount on the linked invoice (write-off is recorded as
such, with its reason, so the balance is not left to be dunned);
a hire-only dispute resolves without a credit note because no
invoice balance exists to move. Rejection moves nothing.
Withdrawal is the opener's alone.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.invoicing import load_invoice
from standfast.money import basis_points
from standfast.payments import issue_credit_note
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_not_before,
    require_positive_int,
    require_segregated,
    require_status,
    require_text,
)

DISPUTE_STATUSES = (
    "open",
    "under_review",
    "resolved_credit",
    "resolved_writeoff",
    "rejected",
    "withdrawn",
)
OPEN_STATUSES = ("open", "under_review")
EVIDENCE_KINDS = ("note", "document_path", "customer_message", "internal")

_DISPUTE_SELECT = (
    "SELECT d.*, c.name AS customer_name,"
    " i.reference AS invoice_reference, h.reference AS hire_reference"
    " FROM disputes d"
    " JOIN customers c ON c.id = d.customer_id"
    " LEFT JOIN invoices i ON i.id = d.invoice_id"
    " LEFT JOIN hires h ON h.id = d.hire_id"
)


def _dispute_row(conn: sqlite3.Connection, dispute_id: int) -> Row:
    return require_row(
        conn,
        _DISPUTE_SELECT + " WHERE d.id = ?",
        (dispute_id,),
        f"dispute {dispute_id} does not exist",
        code="dispute_not_found",
    )


def open_dispute(
    db: Database,
    *,
    actor: str,
    amount_cents: int,
    reason: str,
    opened_on: date,
    invoice_id: int | None = None,
    hire_id: int | None = None,
) -> Row:
    """Open a dispute for an exact amount of an invoice or hire."""
    actor = require_actor(actor)
    require_positive_int(amount_cents, field="disputed amount")
    clean_reason = require_text(reason, field="dispute reason")
    if invoice_id is None and hire_id is None:
        raise ValidationError("a dispute needs an invoice or a hire", code="dispute_link_required")
    with db.transaction() as conn:
        customer_id: int | None = None
        if invoice_id is not None:
            invoice = load_invoice(conn, invoice_id, as_of=opened_on)
            # load_invoice derives part_paid/overdue from the stored
            # 'issued'; all three are live, disputable states.
            if str(invoice["status"]) not in ("issued", "part_paid", "overdue"):
                raise StateError(
                    f"invoice {invoice['reference']} is {invoice['status']};"
                    " only issued invoices can be disputed",
                    code="dispute_invoice_not_issued",
                )
            balance = int(invoice["balance_cents"])
            if amount_cents > balance:
                raise ConflictError(
                    f"disputed {amount_cents} cents exceeds the balance of"
                    f" {balance} cents on invoice {invoice['reference']}",
                    code="dispute_exceeds_balance",
                )
            require_date_not_before(
                opened_on,
                invoice["issued_on"],
                f"dispute date {opened_on.isoformat()} is before invoice"
                f" {invoice['reference']} was issued {invoice['issued_on']}",
                code="dispute_before_issue",
            )
            customer_id = int(invoice["customer_id"])
            if hire_id is None and invoice["hire_id"] is not None:
                hire_id = int(invoice["hire_id"])
        if hire_id is not None:
            hire = require_row(
                conn,
                "SELECT * FROM hires WHERE id = ?",
                (hire_id,),
                f"hire {hire_id} does not exist",
                code="hire_not_found",
            )
            if customer_id is not None and int(hire["customer_id"]) != customer_id:
                raise ConflictError(
                    "invoice and hire belong to different customers",
                    code="dispute_customer_mismatch",
                )
            customer_id = int(hire["customer_id"])
        cursor = conn.execute(
            "INSERT INTO disputes (reference, customer_id, invoice_id, hire_id,"
            " amount_cents, reason, opened_on, opened_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                invoice_id,
                hire_id,
                amount_cents,
                clean_reason,
                opened_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        dispute_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "disputes", dispute_id, "DSP")
        db.audit(
            conn,
            actor,
            "dispute.open",
            "dispute",
            dispute_id,
            {
                "reference": reference,
                "invoice_id": invoice_id,
                "hire_id": hire_id,
                "amount_cents": amount_cents,
            },
        )
        return _dispute_row(conn, dispute_id)


def get_dispute(db: Database, dispute_id: int) -> Row:
    with db.read() as conn:
        dispute = _dispute_row(conn, dispute_id)
        dispute["evidence"] = fetch_all(
            conn,
            "SELECT * FROM dispute_evidence WHERE dispute_id = ? ORDER BY id",
            (dispute_id,),
        )
    return dispute


def list_disputes(
    db: Database,
    *,
    status: str | None = None,
    customer_id: int | None = None,
    invoice_id: int | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, DISPUTE_STATUSES, field="dispute status")
    return filtered_rows(
        db,
        _DISPUTE_SELECT,
        filters={
            "d.status = ?": status,
            "d.customer_id = ?": customer_id,
            "d.invoice_id = ?": invoice_id,
        },
        suffix=" ORDER BY d.opened_on, d.id",
    )


def add_evidence(
    db: Database,
    *,
    actor: str,
    dispute_id: int,
    kind: str,
    body: str,
) -> Row:
    """Append evidence while the dispute is live; never edited."""
    actor = require_actor(actor)
    clean_kind = require_choice(kind, EVIDENCE_KINDS, field="evidence kind")
    clean_body = require_text(body, field="evidence")
    with db.transaction() as conn:
        dispute = _dispute_row(conn, dispute_id)
        require_status(
            dispute,
            OPEN_STATUSES,
            f"dispute {dispute['reference']} is {dispute['status']}; evidence is closed",
            code="dispute_transition_invalid",
        )
        cursor = conn.execute(
            "INSERT INTO dispute_evidence (dispute_id, kind, body, recorded_by,"
            " recorded_at) VALUES (?, ?, ?, ?, ?)",
            (dispute_id, clean_kind, clean_body, actor, db.now_iso()),
        )
        evidence_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "dispute.evidence",
            "dispute",
            dispute_id,
            {"evidence_id": evidence_id, "kind": clean_kind},
        )
        return require_row(
            conn,
            "SELECT * FROM dispute_evidence WHERE id = ?",
            (evidence_id,),
            "evidence vanished",
            code="dispute_evidence_not_found",
        )


def start_review(db: Database, *, actor: str, dispute_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        dispute = _dispute_row(conn, dispute_id)
        require_status(
            dispute,
            ("open",),
            f"dispute {dispute['reference']} is {dispute['status']};"
            " only open disputes enter review",
            code="dispute_transition_invalid",
        )
        conn.execute("UPDATE disputes SET status = 'under_review' WHERE id = ?", (dispute_id,))
        db.audit(conn, actor, "dispute.review", "dispute", dispute_id)
        return _dispute_row(conn, dispute_id)


def _resolve(
    db: Database,
    *,
    actor: str,
    dispute_id: int,
    status: str,
    resolved_on: date,
    notes: str | None,
) -> Row:
    actor = require_actor(actor)
    clean_notes = optional_text(notes, field="resolution notes")
    with db.transaction() as conn:
        dispute = _dispute_row(conn, dispute_id)
        require_status(
            dispute,
            OPEN_STATUSES,
            f"dispute {dispute['reference']} is already {dispute['status']}",
            code="dispute_transition_invalid",
        )
        if status == "withdrawn":
            if actor != str(dispute["opened_by"]):
                raise ConflictError(
                    f"only the opener ({dispute['opened_by']}) can withdraw"
                    f" dispute {dispute['reference']}",
                    code="dispute_withdraw_not_opener",
                )
        else:
            require_segregated(
                actor,
                dispute["opened_by"],
                f"{actor} opened dispute {dispute['reference']} and cannot"
                " resolve it; resolution is segregated",
                code="dispute_resolution_segregated",
            )
        require_date_not_before(
            resolved_on,
            dispute["opened_on"],
            f"resolution date {resolved_on.isoformat()} is before the"
            f" dispute opened {dispute['opened_on']}",
            code="dispute_resolve_before_open",
        )
        credit_note_id: int | None = None
        if status in ("resolved_credit", "resolved_writeoff") and dispute["invoice_id"]:
            label = "credit" if status == "resolved_credit" else "write-off"
            credited = issue_credit_note(
                db,
                actor=actor,
                invoice_id=int(dispute["invoice_id"]),
                amount_cents=int(dispute["amount_cents"]),
                reason=f"Dispute {dispute['reference']} {label}: {dispute['reason']}",
                issued_on=resolved_on,
            )
            credit_note_id = int(credited["credit_note"]["id"])
        conn.execute(
            "UPDATE disputes SET status = ?, resolved_on = ?, resolved_by = ?,"
            " resolution_notes = ?, credit_note_id = ? WHERE id = ?",
            (status, resolved_on.isoformat(), actor, clean_notes, credit_note_id, dispute_id),
        )
        db.audit(
            conn,
            actor,
            f"dispute.{status}",
            "dispute",
            dispute_id,
            {"amount_cents": dispute["amount_cents"], "credit_note_id": credit_note_id},
        )
        resolved = _dispute_row(conn, dispute_id)
        resolved["credit_note_id"] = credit_note_id
        return resolved


def resolve_credit(
    db: Database, *, actor: str, dispute_id: int, resolved_on: date, notes: str | None = None
) -> Row:
    """Uphold the dispute: credit the disputed amount exactly."""
    return _resolve(
        db,
        actor=actor,
        dispute_id=dispute_id,
        status="resolved_credit",
        resolved_on=resolved_on,
        notes=notes,
    )


def resolve_writeoff(
    db: Database, *, actor: str, dispute_id: int, resolved_on: date, notes: str | None = None
) -> Row:
    """Write the disputed amount off (credit note, labelled as such)."""
    return _resolve(
        db,
        actor=actor,
        dispute_id=dispute_id,
        status="resolved_writeoff",
        resolved_on=resolved_on,
        notes=notes,
    )


def reject_dispute(
    db: Database, *, actor: str, dispute_id: int, resolved_on: date, notes: str | None = None
) -> Row:
    """Reject the dispute; the balance stands and dunning resumes."""
    return _resolve(
        db,
        actor=actor,
        dispute_id=dispute_id,
        status="rejected",
        resolved_on=resolved_on,
        notes=notes,
    )


def withdraw_dispute(
    db: Database, *, actor: str, dispute_id: int, resolved_on: date, notes: str | None = None
) -> Row:
    """The opener withdraws the dispute; nothing moves."""
    return _resolve(
        db,
        actor=actor,
        dispute_id=dispute_id,
        status="withdrawn",
        resolved_on=resolved_on,
        notes=notes,
    )


def dispute_ageing(db: Database, *, as_of: date) -> Row:
    """Open disputes by age bucket, with exact contested totals."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _DISPUTE_SELECT + " WHERE d.status IN ('open', 'under_review') AND d.opened_on <= ?"
            " ORDER BY d.opened_on, d.id",
            (as_of.isoformat(),),
        )
    buckets: dict[str, list[Row]] = {"0_7": [], "8_30": [], "31_60": [], "over_60": []}
    for row in rows:
        age = (as_of - date.fromisoformat(str(row["opened_on"]))).days
        row["age_days"] = age
        key = "0_7" if age <= 7 else "8_30" if age <= 30 else "31_60" if age <= 60 else "over_60"
        buckets[key].append(row)
    return {
        "as_of": as_of.isoformat(),
        "open_count": len(rows),
        "open_amount_cents": sum(int(row["amount_cents"]) for row in rows),
        "buckets": {
            key: {
                "count": len(items),
                "amount_cents": sum(int(item["amount_cents"]) for item in items),
                "disputes": items,
            }
            for key, items in buckets.items()
        },
    }


def open_dispute_invoice_ids(conn: sqlite3.Connection) -> set[int]:
    """Invoices whose dunning is paused by a live dispute."""
    return {
        int(row["invoice_id"])
        for row in fetch_all(
            conn,
            "SELECT DISTINCT invoice_id FROM disputes"
            " WHERE invoice_id IS NOT NULL AND status IN ('open', 'under_review')",
        )
    }


def dispute_summary(db: Database, *, as_of: date) -> Row:
    """Resolution outcomes and open exposure, exact cents.

    Uphold rate is basis points of resolved-by-decision disputes
    (credit + write-off over credit + write-off + rejected);
    withdrawn disputes are excluded from the denominator and
    stated, never folded in. ``None`` when nothing has been
    decided -- a rate over zero decisions would be invented.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n, COALESCE(SUM(amount_cents), 0) AS cents"
            " FROM disputes GROUP BY status",
        )
        oldest = fetch_all(
            conn,
            "SELECT reference, opened_on FROM disputes"
            " WHERE status IN ('open', 'under_review') ORDER BY opened_on, id LIMIT 1",
        )
    by_status = {status: {"count": 0, "amount_cents": 0} for status in DISPUTE_STATUSES}
    for row in rows:
        by_status[str(row["status"])] = {
            "count": int(row["n"]),
            "amount_cents": int(row["cents"]),
        }
    upheld = by_status["resolved_credit"]["count"] + by_status["resolved_writeoff"]["count"]
    decided = upheld + by_status["rejected"]["count"]
    return {
        "as_of": as_of.isoformat(),
        "by_status": by_status,
        "open_count": by_status["open"]["count"] + by_status["under_review"]["count"],
        "open_amount_cents": by_status["open"]["amount_cents"]
        + by_status["under_review"]["amount_cents"],
        "upheld_count": upheld,
        "decided_count": decided,
        "uphold_rate_bp": basis_points(upheld, decided),
        "oldest_open": (
            {
                "reference": oldest[0]["reference"],
                "opened_on": oldest[0]["opened_on"],
                "age_days": (as_of - date.fromisoformat(str(oldest[0]["opened_on"]))).days,
            }
            if oldest
            else None
        ),
    }
