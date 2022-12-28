"""Timesheet lifecycle: draft -> submitted -> approved -> paid.

Segregation is the point: the approver (or rejecter) cannot be the
person who submitted the sheet, enforced here and by a schema CHECK.
Rejection needs a reason and returns the sheet to an editable state
(editing clears the rejection). An empty sheet cannot be submitted.
Paying is a record that payroll ran, not a payment itself -- no money
moves in Standfast.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.timesheets import _timesheet_row, monday_of
from standfast.validate import require_actor, require_text
from standfast.workforce import _crew_row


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


def create_crew_week(db: Database, *, actor: str, crew_id: int, week_start: date) -> Row:
    """Open a draft timesheet for every active member of a crew.

    Members who already have a sheet for the week are reported as
    skipped, never duplicated or reset; inactive members are skipped
    as inactive. One transaction: either the week's sheets are opened
    together or none are.
    """
    actor = require_actor(actor)
    if monday_of(week_start) != week_start:
        raise ValidationError(
            f"week start {week_start} is not a Monday",
            code="timesheet_week_not_monday",
        )
    created: list[Row] = []
    skipped: list[Row] = []
    with db.transaction() as conn:
        _crew_row(conn, crew_id)
        members = fetch_all(
            conn,
            "SELECT * FROM crew_members WHERE crew_id = ? ORDER BY name",
            (crew_id,),
        )
        for member in members:
            if not member["active"]:
                skipped.append(
                    {"member_id": member["id"], "member_name": member["name"], "reason": "inactive"}
                )
                continue
            existing = fetch_one(
                conn,
                "SELECT id FROM timesheets WHERE member_id = ? AND week_start = ?",
                (member["id"], week_start.isoformat()),
            )
            if existing is not None:
                skipped.append(
                    {
                        "member_id": member["id"],
                        "member_name": member["name"],
                        "reason": "already_exists",
                        "timesheet_id": existing["id"],
                    }
                )
                continue
            cursor = conn.execute(
                "INSERT INTO timesheets (member_id, week_start, status, created_by,"
                " created_at) VALUES (?, ?, 'draft', ?, ?)",
                (member["id"], week_start.isoformat(), actor, db.now_iso()),
            )
            sheet_id = int(cursor.lastrowid or 0)
            db.audit(
                conn,
                actor=actor,
                action="timesheet.create",
                entity_type="timesheet",
                entity_id=sheet_id,
                detail={
                    "member_id": member["id"],
                    "week_start": week_start.isoformat(),
                    "bulk": True,
                },
            )
            created.append(_timesheet_row(conn, sheet_id))
    return {
        "crew_id": crew_id,
        "week_start": week_start.isoformat(),
        "created": created,
        "skipped": skipped,
    }
