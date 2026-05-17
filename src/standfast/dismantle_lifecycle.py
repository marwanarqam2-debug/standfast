"""Dismantle lifecycle: activate, strike, record recovery, close.

Sequence is enforced through the shared plan-step core: a step
starts only when every earlier step is resolved, and late
completion requires a delay reason recorded at the time.
Recovery is recorded against the creation snapshot -- accounted
units (recovered + damaged + lost) can never exceed issued
units -- and a plan completes only when every step is resolved
and every recovery line is recorded, so the variance report is
never built on partial counts.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.dismantle import plan_row, step_row
from standfast.errors import ConflictError, ValidationError
from standfast.plan_steps import (
    require_all_resolved,
    require_exact_weights,
    require_sequence_clear,
)
from standfast.store import Database, Row, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_status,
    require_text,
)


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
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = plan_row(conn, plan_id, as_of=effective)
        require_status(
            plan,
            ("draft",),
            f"plan {plan['reference']} is {plan['status']}, not draft",
            code="dismantle_plan_not_draft",
        )
        require_exact_weights(
            plan,
            no_steps_code="dismantle_plan_no_steps",
            weights_code="dismantle_weights_not_10000",
        )
        if not plan["recovery_lines"]:
            raise ConflictError(
                f"plan {plan['reference']} has no recovery lines; the hire"
                " had nothing outstanding at creation",
                code="dismantle_no_recovery_lines",
            )
        conn.execute(
            "UPDATE dismantle_plans SET status = 'active', actual_start = ? WHERE id = ?",
            (effective.isoformat(), plan_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.plan_activate",
            "dismantle_plan",
            plan_id,
            {"steps": plan["step_count"]},
        )
        return plan_row(conn, plan_id, as_of=effective)


def start_step(db: Database, *, actor: str, step_id: int, as_of: date | None = None) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = step_row(conn, step_id)
        plan = _active_plan(conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("pending",),
            f"step {step['sequence']} is {step['status']}, not pending",
            code="dismantle_step_not_pending",
        )
        require_sequence_clear(plan, step, code="dismantle_step_blocked")
        conn.execute(
            "UPDATE dismantle_steps SET status = 'in_progress', actual_start = ? WHERE id = ?",
            (effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.step_start",
            "dismantle_plan",
            int(step["plan_id"]),
            {"step_id": step_id, "sequence": step["sequence"]},
        )
        return step_row(conn, step_id)


def complete_step(
    db: Database,
    *,
    actor: str,
    step_id: int,
    as_of: date | None = None,
    delay_reason: str | None = None,
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = step_row(conn, step_id)
        _active_plan(conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("in_progress",),
            f"step {step['sequence']} is {step['status']}, not in progress",
            code="dismantle_step_not_in_progress",
        )
        planned_end = date.fromisoformat(str(step["planned_end"]))
        clean_delay = optional_text(delay_reason, field="delay reason")
        if effective > planned_end and clean_delay is None:
            raise ValidationError(
                f"step {step['sequence']} planned to end {planned_end.isoformat()};"
                " completing late requires a delay_reason",
                code="dismantle_delay_reason_required",
            )
        conn.execute(
            "UPDATE dismantle_steps SET status = 'completed', actual_end = ?,"
            " delay_reason = ? WHERE id = ?",
            (effective.isoformat(), clean_delay, step_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.step_complete",
            "dismantle_plan",
            int(step["plan_id"]),
            {"step_id": step_id, "sequence": step["sequence"], "late": effective > planned_end},
        )
        return step_row(conn, step_id)


def skip_step(
    db: Database, *, actor: str, step_id: int, reason: str, as_of: date | None = None
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="skip reason")
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = step_row(conn, step_id)
        _active_plan(conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("pending", "in_progress"),
            f"step {step['sequence']} is {step['status']} and cannot be skipped",
            code="dismantle_step_not_skippable",
        )
        conn.execute(
            "UPDATE dismantle_steps SET status = 'skipped', skip_reason = ?,"
            " actual_end = ? WHERE id = ?",
            (clean_reason, effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.step_skip",
            "dismantle_plan",
            int(step["plan_id"]),
            {"step_id": step_id, "reason": clean_reason},
        )
        return step_row(conn, step_id)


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
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _active_plan(conn, plan_id, as_of=effective)
        require_all_resolved(plan, code="dismantle_plan_unresolved")
        unrecorded = [
            line["sku"] for line in plan["recovery_lines"] if line["recovered_quantity"] is None
        ]
        if unrecorded:
            raise ConflictError(
                f"recovery not recorded for: {', '.join(unrecorded)}",
                code="dismantle_recovery_unrecorded",
            )
        conn.execute(
            "UPDATE dismantle_plans SET status = 'completed', actual_end = ?,"
            " completed_by = ?, completed_at = ? WHERE id = ?",
            (effective.isoformat(), actor, db.now_iso(), plan_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.plan_complete",
            "dismantle_plan",
            plan_id,
            {"progress_bp": plan["progress_bp"], "recovery": plan["recovery"]},
        )
        return plan_row(conn, plan_id, as_of=effective)


def cancel_plan(
    db: Database, *, actor: str, plan_id: int, reason: str, as_of: date | None = None
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = plan_row(conn, plan_id, as_of=effective)
        require_status(
            plan,
            ("draft", "active"),
            f"plan {plan['reference']} is {plan['status']} and cannot be cancelled",
            code="dismantle_plan_not_cancellable",
        )
        conn.execute(
            "UPDATE dismantle_plans SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, plan_id),
        )
        db.audit(
            conn,
            actor,
            "dismantle.plan_cancel",
            "dismantle_plan",
            plan_id,
            {"reason": clean_reason},
        )
        return plan_row(conn, plan_id, as_of=effective)
