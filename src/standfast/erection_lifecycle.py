"""Erection lifecycle: activate, start, complete, skip, close.

Sequence is enforced: a step starts only when every earlier step
is completed or skipped. Hold points complete only with an
inspection sign-off -- a linked inspection that passed or was
advisory (a failed inspection signs off nothing), or a named
sign-off by someone other than the completing actor. Late
completion requires a delay reason recorded at the time.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.erection import plan_row, step_row
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_one
from standfast.validate import optional_text, require_actor, require_text


def activate_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = plan_row(conn, plan_id, as_of=effective)
        if plan["status"] != "draft":
            raise StateError(
                f"plan {plan['reference']} is {plan['status']}, not draft",
                code="erection_plan_not_draft",
            )
        if not plan["steps"]:
            raise ConflictError(
                f"plan {plan['reference']} has no steps", code="erection_plan_no_steps"
            )
        if plan["total_weight_bp"] != 10_000:
            raise ConflictError(
                f"plan {plan['reference']} step weights sum to"
                f" {plan['total_weight_bp']}bp, not 10000bp; progress must be exact",
                code="erection_weights_not_10000",
            )
        conn.execute(
            "UPDATE erection_plans SET status = 'active', actual_start = ? WHERE id = ?",
            (effective.isoformat(), plan_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.plan_activate",
            entity_type="erection_plan",
            entity_id=plan_id,
            detail={"steps": plan["step_count"]},
        )
        return plan_row(conn, plan_id, as_of=effective)


def _active_plan(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    plan = plan_row(conn, plan_id, as_of=as_of)
    if plan["status"] != "active":
        raise StateError(
            f"plan {plan['reference']} is {plan['status']}, not active",
            code="erection_plan_not_active",
        )
    return plan


def start_step(db: Database, *, actor: str, step_id: int, as_of: date | None = None) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = step_row(conn, step_id)
        plan = _active_plan(conn, int(step["plan_id"]), as_of=effective)
        if step["status"] != "pending":
            raise StateError(
                f"step {step['sequence']} is {step['status']}, not pending",
                code="erection_step_not_pending",
            )
        blockers = [
            s
            for s in plan["steps"]
            if int(s["sequence"]) < int(step["sequence"])
            and s["status"] not in ("completed", "skipped")
        ]
        if blockers:
            names = ", ".join(f"{s['sequence']}. {s['title']} ({s['status']})" for s in blockers)
            raise ConflictError(
                f"earlier steps are unresolved: {names}",
                code="erection_step_blocked",
            )
        conn.execute(
            "UPDATE erection_steps SET status = 'in_progress', actual_start = ? WHERE id = ?",
            (effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.step_start",
            entity_type="erection_plan",
            entity_id=int(step["plan_id"]),
            detail={"step_id": step_id, "sequence": step["sequence"]},
        )
        return step_row(conn, step_id)


def complete_step(
    db: Database,
    *,
    actor: str,
    step_id: int,
    as_of: date | None = None,
    inspection_id: int | None = None,
    signoff_by: str | None = None,
    delay_reason: str | None = None,
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = step_row(conn, step_id)
        plan = _active_plan(conn, int(step["plan_id"]), as_of=effective)
        if step["status"] != "in_progress":
            raise StateError(
                f"step {step['sequence']} is {step['status']}, not in progress",
                code="erection_step_not_in_progress",
            )
        clean_signoff = optional_text(signoff_by, field="sign-off by", max_length=100)
        if step["hold_point"]:
            if inspection_id is not None:
                inspection = fetch_one(
                    conn, "SELECT * FROM inspections WHERE id = ?", (inspection_id,)
                )
                if inspection is None:
                    raise ValidationError(
                        f"inspection {inspection_id} does not exist",
                        code="inspection_not_found",
                    )
                if inspection["result"] == "fail":
                    raise ConflictError(
                        "a failed inspection cannot sign off a hold point",
                        code="erection_hold_point_failed_inspection",
                    )
                if plan["hire_id"] is not None and int(inspection["hire_id"]) != int(
                    plan["hire_id"]
                ):
                    raise ConflictError(
                        "inspection belongs to a different hire than the plan",
                        code="erection_hold_point_hire_mismatch",
                    )
                clean_signoff = clean_signoff or str(inspection["inspector"])
            elif clean_signoff is None:
                raise ConflictError(
                    f"step {step['sequence']} is a hold point: completion needs"
                    " an inspection_id or a named signoff_by",
                    code="erection_hold_point_signoff_required",
                )
            elif clean_signoff == actor:
                raise ConflictError(
                    "hold-point sign-off must come from someone other than"
                    f" the completing actor ({actor})",
                    code="erection_hold_point_segregation",
                )
        planned_end = date.fromisoformat(str(step["planned_end"]))
        clean_delay = optional_text(delay_reason, field="delay reason")
        if effective > planned_end and clean_delay is None:
            raise ValidationError(
                f"step {step['sequence']} planned to end {planned_end.isoformat()};"
                " completing late requires a delay_reason",
                code="erection_delay_reason_required",
            )
        conn.execute(
            "UPDATE erection_steps SET status = 'completed', actual_end = ?,"
            " inspection_id = ?, signoff_by = ?, signoff_at = ?,"
            " delay_reason = ? WHERE id = ?",
            (
                effective.isoformat(),
                inspection_id,
                clean_signoff,
                db.now_iso() if clean_signoff else None,
                clean_delay,
                step_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.step_complete",
            entity_type="erection_plan",
            entity_id=int(step["plan_id"]),
            detail={
                "step_id": step_id,
                "sequence": step["sequence"],
                "hold_point": bool(step["hold_point"]),
                "signoff_by": clean_signoff,
                "late": effective > planned_end,
            },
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
        if step["status"] not in ("pending", "in_progress"):
            raise StateError(
                f"step {step['sequence']} is {step['status']} and cannot be skipped",
                code="erection_step_not_skippable",
            )
        if step["hold_point"]:
            raise ConflictError(
                f"step {step['sequence']} is a hold point and cannot be skipped",
                code="erection_hold_point_not_skippable",
            )
        conn.execute(
            "UPDATE erection_steps SET status = 'skipped', skip_reason = ?,"
            " actual_end = ? WHERE id = ?",
            (clean_reason, effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.step_skip",
            entity_type="erection_plan",
            entity_id=int(step["plan_id"]),
            detail={"step_id": step_id, "reason": clean_reason},
        )
        return step_row(conn, step_id)


def complete_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _active_plan(conn, plan_id, as_of=effective)
        unresolved = [s for s in plan["steps"] if s["status"] not in ("completed", "skipped")]
        if unresolved:
            names = ", ".join(f"{s['sequence']}. {s['title']}" for s in unresolved)
            raise ConflictError(
                f"unresolved steps remain: {names}", code="erection_plan_unresolved"
            )
        conn.execute(
            "UPDATE erection_plans SET status = 'completed', actual_end = ?,"
            " completed_by = ?, completed_at = ? WHERE id = ?",
            (effective.isoformat(), actor, db.now_iso(), plan_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.plan_complete",
            entity_type="erection_plan",
            entity_id=plan_id,
            detail={
                "progress_bp": plan["progress_bp"],
                "resolved_bp": plan["resolved_bp"],
            },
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
        if plan["status"] not in ("draft", "active"):
            raise StateError(
                f"plan {plan['reference']} is {plan['status']} and cannot be cancelled",
                code="erection_plan_not_cancellable",
            )
        conn.execute(
            "UPDATE erection_plans SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, plan_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="erection.plan_cancel",
            entity_type="erection_plan",
            entity_id=plan_id,
            detail={"reason": clean_reason},
        )
        return plan_row(conn, plan_id, as_of=effective)
