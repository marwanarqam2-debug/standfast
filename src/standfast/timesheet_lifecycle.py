"""Timesheet lifecycle: draft -> submitted -> approved -> paid.

Segregation is the point: the approver (or rejecter) cannot be the
person who submitted the sheet, enforced here and by a schema CHECK.
Rejection needs a reason and returns the sheet to an editable state
(editing clears the rejection). An empty sheet cannot be submitted.
Paying is a record that payroll ran, not a payment itself -- no money
moves in Standfast.
"""

from __future__ import annotations

from standfast.errors import ConflictError, StateError
from standfast.store import Database, Row
from standfast.timesheets import _timesheet_row
from standfast.validate import require_actor, require_text


def submit_timesheet(db: Database, *, actor: str, timesheet_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        sheet = _timesheet_row(conn, timesheet_id)
        if sheet["status"] not in ("draft", "rejected"):
            raise StateError(
                f"timesheet {timesheet_id} is {sheet['status']}; only draft or"
                " rejected sheets can be submitted",
                code="timesheet_transition_invalid",
            )
        if int(sheet["total_minutes"]) == 0:
            raise ConflictError(
                f"timesheet {timesheet_id} has no entries; nothing to submit",
                code="timesheet_empty",
            )
        conn.execute(
            "UPDATE timesheets SET status = 'submitted', submitted_by = ?,"
            " submitted_at = ?, rejected_by = NULL, rejected_at = NULL,"
            " rejection_reason = NULL WHERE id = ?",
            (actor, db.now_iso(), timesheet_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="timesheet.submit",
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={
                "member": sheet["member_name"],
                "week_start": sheet["week_start"],
                "total_minutes": sheet["total_minutes"],
                "total_cost_cents": sheet["total_cost_cents"],
            },
        )
        return _timesheet_row(conn, timesheet_id)


def _decide(
    db: Database,
    *,
    actor: str,
    timesheet_id: int,
    approve: bool,
    reason: str | None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason or "", field="rejection reason") if not approve else None
    with db.transaction() as conn:
        sheet = _timesheet_row(conn, timesheet_id)
        if sheet["status"] != "submitted":
            raise StateError(
                f"timesheet {timesheet_id} is {sheet['status']}; only submitted"
                " sheets can be decided",
                code="timesheet_transition_invalid",
            )
        if actor == sheet["submitted_by"]:
            raise ConflictError(
                f"{actor} submitted timesheet {timesheet_id} and cannot"
                f" {'approve' if approve else 'reject'} it; segregation of duties",
                code="timesheet_segregation",
            )
        if approve:
            conn.execute(
                "UPDATE timesheets SET status = 'approved', approved_by = ?,"
                " approved_at = ? WHERE id = ?",
                (actor, db.now_iso(), timesheet_id),
            )
            action, detail = "timesheet.approve", {}
        else:
            conn.execute(
                "UPDATE timesheets SET status = 'rejected', rejected_by = ?,"
                " rejected_at = ?, rejection_reason = ? WHERE id = ?",
                (actor, db.now_iso(), clean_reason, timesheet_id),
            )
            action, detail = "timesheet.reject", {"reason": clean_reason}
        db.audit(
            conn,
            actor=actor,
            action=action,
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={
                "member": sheet["member_name"],
                "week_start": sheet["week_start"],
                "submitted_by": sheet["submitted_by"],
                **detail,
            },
        )
        return _timesheet_row(conn, timesheet_id)


def approve_timesheet(db: Database, *, actor: str, timesheet_id: int) -> Row:
    return _decide(db, actor=actor, timesheet_id=timesheet_id, approve=True, reason=None)


def reject_timesheet(db: Database, *, actor: str, timesheet_id: int, reason: str) -> Row:
    return _decide(db, actor=actor, timesheet_id=timesheet_id, approve=False, reason=reason)


def mark_timesheet_paid(db: Database, *, actor: str, timesheet_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        sheet = _timesheet_row(conn, timesheet_id)
        if sheet["status"] != "approved":
            raise StateError(
                f"timesheet {timesheet_id} is {sheet['status']}; only approved"
                " sheets can be marked paid",
                code="timesheet_transition_invalid",
            )
        conn.execute(
            "UPDATE timesheets SET status = 'paid', paid_by = ?, paid_at = ? WHERE id = ?",
            (actor, db.now_iso(), timesheet_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="timesheet.paid",
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={
                "member": sheet["member_name"],
                "week_start": sheet["week_start"],
                "total_cost_cents": sheet["total_cost_cents"],
            },
        )
        return _timesheet_row(conn, timesheet_id)
