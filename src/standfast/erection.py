"""Erection plans: sequenced build steps with hold points.

A plan is draft until its step weights sum to exactly 10000 basis
points -- progress is then exact arithmetic, never an estimate
typed into a box. Steps run in sequence: a step cannot start
while an earlier step is unresolved. Hold-point steps cannot
complete without an inspection sign-off (a linked passing/advisory
inspection, or a named sign-off by someone other than the actor
completing it). Completing late requires a delay reason.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_text,
)

PLAN_STATUSES = ("draft", "active", "completed", "cancelled")
STEP_KINDS = (
    "foundation",
    "base",
    "standards",
    "lifts",
    "bracing",
    "ties",
    "boards",
    "guardrails",
    "inspection",
    "handover",
    "other",
)
STEP_STATUSES = ("pending", "in_progress", "completed", "skipped")

# Closed allowlist of linkable tables: (table, label, code).
_LINKS = {
    "design_id": ("designs", "design", "design_not_found"),
    "hire_id": ("hires", "hire", "hire_not_found"),
    "site_id": ("sites", "site", "site_not_found"),
    "crew_id": ("crews", "crew", "crew_not_found"),
    "kit_id": ("kits", "kit", "kit_not_found"),
}


def _require_link(conn: sqlite3.Connection, field: str, value: int | None) -> None:
    if value is None:
        return
    table, label, code = _LINKS[field]
    require_row(
        conn,
        f"SELECT id FROM {table} WHERE id = ?",  # noqa: S608
        (value,),
        f"{label} {value} does not exist",
        code=code,
    )


def decorate_plan(row: Row, steps: list[Row], *, as_of: date) -> Row:
    total_weight = sum(int(step["weight_bp"]) for step in steps)
    progress = sum(int(step["weight_bp"]) for step in steps if step["status"] == "completed")
    resolved = sum(
        int(step["weight_bp"]) for step in steps if step["status"] in ("completed", "skipped")
    )
    row["steps"] = steps
    row["step_count"] = len(steps)
    row["total_weight_bp"] = total_weight
    row["progress_bp"] = progress
    row["resolved_bp"] = resolved
    row["overdue_steps"] = sum(
        1
        for step in steps
        if step["status"] in ("pending", "in_progress")
        and date.fromisoformat(str(step["planned_end"])) < as_of
    )
    return row


def plan_row(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    row = require_row(
        conn,
        "SELECT * FROM erection_plans WHERE id = ?",
        (plan_id,),
        f"erection plan {plan_id} does not exist",
        code="erection_plan_not_found",
    )
    steps = fetch_all(
        conn,
        "SELECT * FROM erection_steps WHERE plan_id = ? ORDER BY sequence, id",
        (plan_id,),
    )
    return decorate_plan(row, steps, as_of=as_of)


def step_row(conn: sqlite3.Connection, step_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM erection_steps WHERE id = ?",
        (step_id,),
        f"erection step {step_id} does not exist",
        code="erection_step_not_found",
    )


def create_plan(
    db: Database,
    *,
    actor: str,
    name: str,
    planned_start: date,
    planned_end: date,
    design_id: int | None = None,
    hire_id: int | None = None,
    site_id: int | None = None,
    crew_id: int | None = None,
    notes: str | None = None,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="plan name")
    require_date_range(
        planned_start, planned_end, start_field="planned start", end_field="planned end"
    )
    with db.transaction() as conn:
        for field, value in (
            ("design_id", design_id),
            ("hire_id", hire_id),
            ("site_id", site_id),
            ("crew_id", crew_id),
        ):
            _require_link(conn, field, value)
        cursor = conn.execute(
            "INSERT INTO erection_plans (reference, name, design_id, hire_id,"
            " site_id, crew_id, planned_start, planned_end, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                design_id,
                hire_id,
                site_id,
                crew_id,
                planned_start.isoformat(),
                planned_end.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        plan_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "erection_plans", plan_id, "ERE")
        db.audit(
            conn,
            actor=actor,
            action="erection.plan_create",
            entity_type="erection_plan",
            entity_id=plan_id,
            detail={"name": clean_name, "hire_id": hire_id, "design_id": design_id},
        )
        return plan_row(conn, plan_id, as_of=as_of or date.today())


def get_plan(db: Database, plan_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return plan_row(conn, plan_id, as_of=as_of or date.today())


def list_plans(
    db: Database,
    *,
    status: str | None = None,
    hire_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(require_choice(status, PLAN_STATUSES, field="plan status"))
    if hire_id is not None:
        clauses.append("hire_id = ?")
        params.append(hire_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    effective = as_of or date.today()
    with db.read() as conn:
        plans = fetch_all(
            conn,
            f"SELECT * FROM erection_plans{where} ORDER BY planned_start, id",  # noqa: S608
            tuple(params),
        )
        return [plan_row(conn, int(plan["id"]), as_of=effective) for plan in plans]


def add_step(
    db: Database,
    *,
    actor: str,
    plan_id: int,
    title: str,
    planned_start: date,
    planned_end: date,
    weight_bp: int,
    kind: str = "other",
    sequence: int | None = None,
    hold_point: bool = False,
    crew_id: int | None = None,
    kit_id: int | None = None,
    notes: str | None = None,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="step title")
    clean_kind = require_choice(kind, STEP_KINDS, field="step kind")
    require_date_range(
        planned_start, planned_end, start_field="planned start", end_field="planned end"
    )
    if not 1 <= weight_bp <= 10_000:
        raise ValidationError(
            f"weight_bp must be 1-10000: {weight_bp}", code="erection_weight_invalid"
        )
    if sequence is not None and sequence <= 0:
        raise ValidationError(
            f"sequence must be positive: {sequence}", code="erection_sequence_invalid"
        )
    with db.transaction() as conn:
        plan = plan_row(conn, plan_id, as_of=as_of or date.today())
        if plan["status"] not in ("draft", "active"):
            raise ConflictError(
                f"plan {plan['reference']} is {plan['status']}; steps cannot be added",
                code="erection_plan_closed",
            )
        _require_link(conn, "crew_id", crew_id)
        _require_link(conn, "kit_id", kit_id)
        if sequence is None:
            row = fetch_one(
                conn,
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next FROM erection_steps"
                " WHERE plan_id = ?",
                (plan_id,),
            )
            sequence = int(row["next"]) if row else 1
        clash = fetch_one(
            conn,
            "SELECT id FROM erection_steps WHERE plan_id = ? AND sequence = ?",
            (plan_id, sequence),
        )
        if clash is not None:
            raise ConflictError(
                f"plan {plan['reference']} already has a step at sequence {sequence}",
                code="erection_sequence_taken",
            )
        cursor = conn.execute(
            "INSERT INTO erection_steps (plan_id, sequence, title, kind,"
            " planned_start, planned_end, weight_bp, hold_point, crew_id,"
            " kit_id, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                plan_id,
                sequence,
                clean_title,
                clean_kind,
                planned_start.isoformat(),
                planned_end.isoformat(),
                weight_bp,
                1 if hold_point else 0,
                crew_id,
                kit_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        step_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="erection.step_add",
            entity_type="erection_plan",
            entity_id=plan_id,
            detail={"step_id": step_id, "sequence": sequence, "weight_bp": weight_bp},
        )
        return step_row(conn, step_id)
