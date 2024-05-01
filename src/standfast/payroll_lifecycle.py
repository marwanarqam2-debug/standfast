"""Pay run lifecycle: approve (segregated), pay, cancel.

Approval is segregated from creation in service and schema.
Paying records method/reference and marks every linked timesheet
paid in the same transaction -- payroll and labour reports share
one truth. Cancelling an unpaid run deletes the timesheet links
so the sheets can enter a corrected run; the cancelled run and
its lines stay as the record of what was not paid.
"""

from __future__ import annotations

from standfast.errors import StateError
from standfast.payroll import PAYMENT_METHODS, pay_run_row
from standfast.store import Database, Row, fetch_all
from standfast.validate import optional_text, require_actor, require_choice, require_text


def approve_pay_run(db: Database, *, actor: str, pay_run_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        run = pay_run_row(conn, pay_run_id)
        if run["status"] != "draft":
            raise StateError(
                f"pay run {run['reference']} is {run['status']}, not draft",
                code="pay_run_not_draft",
            )
        if run["created_by"] == actor:
            raise StateError(
                f"pay run {run['reference']} was created by {actor};"
                " a different actor must approve it",
                code="pay_run_approve_segregation",
            )
        conn.execute(
            "UPDATE pay_runs SET status = 'approved', approved_by = ?,"
            " approved_at = ? WHERE id = ?",
            (actor, db.now_iso(), pay_run_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="payroll.pay_run_approve",
            entity_type="pay_run",
            entity_id=pay_run_id,
            detail={"net_cents": run["net_cents"]},
        )
        return pay_run_row(conn, pay_run_id)


def pay_pay_run(
    db: Database,
    *,
    actor: str,
    pay_run_id: int,
    method: str = "bank_transfer",
    reference: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_method = require_choice(method, PAYMENT_METHODS, field="payment method")
    clean_reference = optional_text(reference, field="payment reference", max_length=100)
    with db.transaction() as conn:
        run = pay_run_row(conn, pay_run_id)
        if run["status"] != "approved":
            raise StateError(
                f"pay run {run['reference']} is {run['status']}, not approved",
                code="pay_run_not_approved",
            )
        sheets = fetch_all(
            conn,
            "SELECT t.id, t.status FROM pay_run_timesheets prt"
            " JOIN timesheets t ON t.id = prt.timesheet_id"
            " WHERE prt.pay_run_id = ?",
            (pay_run_id,),
        )
        not_approved = [s for s in sheets if s["status"] != "approved"]
        if not_approved:
            raise StateError(
                f"{len(not_approved)} linked timesheet(s) are no longer approved;"
                " cancel and recreate the run",
                code="pay_run_timesheet_state",
            )
        conn.execute(
            "UPDATE timesheets SET status = 'paid', paid_by = ?, paid_at = ?"
            " WHERE id IN (SELECT timesheet_id FROM pay_run_timesheets"
            "              WHERE pay_run_id = ?)",
            (actor, db.now_iso(), pay_run_id),
        )
        conn.execute(
            "UPDATE pay_runs SET status = 'paid', paid_by = ?, paid_at = ?,"
            " payment_method = ?, payment_reference = ? WHERE id = ?",
            (actor, db.now_iso(), clean_method, clean_reference, pay_run_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="payroll.pay_run_pay",
            entity_type="pay_run",
            entity_id=pay_run_id,
            detail={
                "method": clean_method,
                "reference": clean_reference,
                "net_cents": run["net_cents"],
                "timesheets": len(sheets),
            },
        )
        return pay_run_row(conn, pay_run_id)


def cancel_pay_run(db: Database, *, actor: str, pay_run_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        run = pay_run_row(conn, pay_run_id)
        if run["status"] not in ("draft", "approved"):
            raise StateError(
                f"pay run {run['reference']} is {run['status']} and cannot be cancelled",
                code="pay_run_not_cancellable",
            )
        conn.execute("DELETE FROM pay_run_timesheets WHERE pay_run_id = ?", (pay_run_id,))
        conn.execute(
            "UPDATE pay_runs SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, pay_run_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="payroll.pay_run_cancel",
            entity_type="pay_run",
            entity_id=pay_run_id,
            detail={"reason": clean_reason},
        )
        return pay_run_row(conn, pay_run_id)
