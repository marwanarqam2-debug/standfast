"""Erection lifecycle: activate, start, complete, skip, close.

Transitions live in the shared plan-step core; this module keeps
the erection-only rules: hold points complete only with an
inspection sign-off -- a linked inspection that passed or was
advisory (a failed inspection signs off nothing), or a named
sign-off by someone other than the completing actor -- and hold
points cannot be skipped.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from standfast import plan_steps
from standfast.erection import KIND
from standfast.errors import ConflictError, ValidationError
from standfast.store import Database, Row, fetch_one
from standfast.validate import optional_text, require_segregated


def activate_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    return plan_steps.activate_plan(KIND, db, actor=actor, plan_id=plan_id, as_of=as_of)


def start_step(db: Database, *, actor: str, step_id: int, as_of: date | None = None) -> Row:
    return plan_steps.start_step(KIND, db, actor=actor, step_id=step_id, as_of=as_of)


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
    def hold_point(
        conn: sqlite3.Connection, plan: Row, step: Row, completing_actor: str
    ) -> tuple[str, tuple[Any, ...], Row]:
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
            else:
                require_segregated(
                    completing_actor,
                    clean_signoff,
                    "hold-point sign-off must come from someone other than"
                    f" the completing actor ({completing_actor})",
                    code="erection_hold_point_segregation",
                )
        return (
            "inspection_id = ?, signoff_by = ?, signoff_at = ?,",
            (inspection_id, clean_signoff, db.now_iso() if clean_signoff else None),
            {"hold_point": bool(step["hold_point"]), "signoff_by": clean_signoff},
        )

    return plan_steps.complete_step(
        KIND,
        db,
        actor=actor,
        step_id=step_id,
        as_of=as_of,
        delay_reason=delay_reason,
        hook=hold_point,
    )


def skip_step(
    db: Database, *, actor: str, step_id: int, reason: str, as_of: date | None = None
) -> Row:
    def no_hold_point(step: Row) -> None:
        if step["hold_point"]:
            raise ConflictError(
                f"step {step['sequence']} is a hold point and cannot be skipped",
                code="erection_hold_point_not_skippable",
            )

    return plan_steps.skip_step(
        KIND, db, actor=actor, step_id=step_id, reason=reason, as_of=as_of, guard=no_hold_point
    )


def complete_plan(db: Database, *, actor: str, plan_id: int, as_of: date | None = None) -> Row:
    return plan_steps.complete_plan(
        KIND,
        db,
        actor=actor,
        plan_id=plan_id,
        as_of=as_of,
        audit_extra=lambda plan: {
            "progress_bp": plan["progress_bp"],
            "resolved_bp": plan["resolved_bp"],
        },
    )


cancel_plan = plan_steps.bind_cancel(KIND)
