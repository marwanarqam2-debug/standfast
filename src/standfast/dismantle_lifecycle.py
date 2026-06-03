"""Dismantle lifecycle: activate, strike, record recovery, close.

Transitions live in the shared plan-step core; this module keeps
the dismantle-only rules: activation needs recovery lines, a
plan completes only when every recovery line is recorded, and
recovery is recorded against the creation snapshot -- accounted
units (recovered + damaged + lost) can never exceed issued
units, so the variance report is never built on partial counts.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast import plan_steps
from standfast.dismantle import KIND, plan_row
from standfast.errors import ConflictError, ValidationError
from standfast.store import Database, Row, fetch_one
from standfast.validate import optional_text, require_actor, require_status


def _active_plan(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    plan = plan_row(conn, plan_id, as_of=as_of)
    require_status(
        plan,
        ("active",),
        f"plan {plan['reference']} is {plan['status']}, not active",
        code="dismantle_plan_not_active",
    )
    return plan


def activate_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    def has_recovery_lines(plan: Row) -> None:
        if not plan["recovery_lines"]:
            raise ConflictError(
                f"plan {plan['reference']} has no recovery lines; the hire"
                " had nothing outstanding at creation",
                code="dismantle_no_recovery_lines",
            )

    return plan_steps.activate_plan(
        KIND, db, actor=actor, plan_id=plan_id, as_of=as_of, extra_check=has_recovery_lines
    )


def start_step(db: Database, *, actor: str, step_id: int, as_of: date | None = None) -> Row:
    return plan_steps.start_step(KIND, db, actor=actor, step_id=step_id, as_of=as_of)


def complete_step(
    db: Database,
    *,
    actor: str,
    step_id: int,
    as_of: date | None = None,
    delay_reason: str | None = None,
) -> Row:
    return plan_steps.complete_step(
        KIND, db, actor=actor, step_id=step_id, as_of=as_of, delay_reason=delay_reason
    )


def skip_step(
    db: Database, *, actor: str, step_id: int, reason: str, as_of: date | None = None
) -> Row:
    return plan_steps.skip_step(KIND, db, actor=actor, step_id=step_id, reason=reason, as_of=as_of)


def record_recovery(
    db: Database,
    *,
    actor: str,
    plan_id: int,
    sku: str,
    recovered_quantity: int,
    damaged_quantity: int = 0,
    lost_quantity: int = 0,
    recorded_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Record the recovered/damaged/lost split for one component.

    Checked against the creation snapshot: the three counts are
    non-negative and their sum never exceeds issued units, so a
    shortfall is stated, never hidden inside an inflated count.
    Re-recording corrects the line and is audited as such.
    """
    actor = require_actor(actor)
    for field, value in (
        ("recovered quantity", recovered_quantity),
        ("damaged quantity", damaged_quantity),
        ("lost quantity", lost_quantity),
    ):
        if value < 0:
            raise ValidationError(f"{field} must not be negative", code="int_negative")
    effective = recorded_on or date.today()
    clean_notes = optional_text(notes, field="notes")
    with db.transaction() as conn:
        plan = _active_plan(conn, plan_id, as_of=effective)
        line = fetch_one(
            conn,
            "SELECT r.* FROM dismantle_recovery_lines r"
            " JOIN components c ON c.id = r.component_id"
            " WHERE r.plan_id = ? AND c.sku = ?",
            (plan_id, sku),
        )
        if line is None:
            raise ValidationError(
                f"plan {plan['reference']} has no recovery line for {sku}",
                code="dismantle_recovery_line_not_found",
            )
        accounted = recovered_quantity + damaged_quantity + lost_quantity
        if accounted > int(line["issued_quantity"]):
            raise ValidationError(
                f"accounted {accounted} exceeds issued {line['issued_quantity']}"
                f" for {sku}; counts cannot invent units",
                code="dismantle_recovery_exceeds_issued",
            )
        correction = line["recovered_quantity"] is not None
        conn.execute(
            "UPDATE dismantle_recovery_lines SET recovered_quantity = ?,"
            " damaged_quantity = ?, lost_quantity = ?, recorded_by = ?,"
            " recorded_on = ?, notes = ? WHERE id = ?",
            (
                recovered_quantity,
                damaged_quantity,
                lost_quantity,
                actor,
                effective.isoformat(),
                clean_notes,
                line["id"],
            ),
        )
        db.audit(
            conn,
            actor,
            "dismantle.recovery_record",
            "dismantle_plan",
            plan_id,
            {
                "sku": sku,
                "recovered": recovered_quantity,
                "damaged": damaged_quantity,
                "lost": lost_quantity,
                "correction": correction,
            },
        )
        return plan_row(conn, plan_id, as_of=effective)


def complete_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    def all_recorded(plan: Row) -> None:
        unrecorded = [
            line["sku"] for line in plan["recovery_lines"] if line["recovered_quantity"] is None
        ]
        if unrecorded:
            raise ConflictError(
                f"recovery not recorded for: {', '.join(unrecorded)}",
                code="dismantle_recovery_unrecorded",
            )

    return plan_steps.complete_plan(
        KIND,
        db,
        actor=actor,
        plan_id=plan_id,
        as_of=as_of,
        extra_check=all_recorded,
        audit_extra=lambda plan: {
            "progress_bp": plan["progress_bp"],
            "recovery": plan["recovery"],
        },
    )


cancel_plan = plan_steps.bind_cancel(KIND)
