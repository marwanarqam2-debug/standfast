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

from standfast.errors import ConflictError
from standfast.plan_steps import (
    PlanKind,
    bind_list,
    choose_sequence,
    decorate_plan,
    fetch_step,
    fetch_steps,
    require_link,
    validate_step_fields,
)
from standfast.references import assign_reference
from standfast.store import Database, Row, require_row
from standfast.validate import (
    optional_text,
    require_actor,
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


def plan_row(conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    row = require_row(
        conn,
        "SELECT * FROM erection_plans WHERE id = ?",
        (plan_id,),
        f"erection plan {plan_id} does not exist",
        code="erection_plan_not_found",
    )
    return decorate_plan(row, fetch_steps(conn, "erection_steps", plan_id), as_of=as_of)


def step_row(conn: sqlite3.Connection, step_id: int) -> Row:
    return fetch_step(
        conn, "erection_steps", step_id, label="erection", code="erection_step_not_found"
    )


KIND = PlanKind("erection", "erection_plans", "erection_steps", plan_row, step_row)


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
            require_link(_LINKS, conn, field, value)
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
            actor,
            "erection.plan_create",
            "erection_plan",
            plan_id,
            {"name": clean_name, "hire_id": hire_id, "design_id": design_id},
        )
        return plan_row(conn, plan_id, as_of=as_of or date.today())


def get_plan(db: Database, plan_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return plan_row(conn, plan_id, as_of=as_of or date.today())


list_plans = bind_list(KIND, PLAN_STATUSES)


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
    clean_title, clean_kind = validate_step_fields(
        "erection",
        title=title,
        kind=kind,
        kinds=STEP_KINDS,
        planned_start=planned_start,
        planned_end=planned_end,
        weight_bp=weight_bp,
        sequence=sequence,
    )
    with db.transaction() as conn:
        plan = plan_row(conn, plan_id, as_of=as_of or date.today())
        if plan["status"] not in ("draft", "active"):
            raise ConflictError(
                f"plan {plan['reference']} is {plan['status']}; steps cannot be added",
                code="erection_plan_closed",
            )
        require_link(_LINKS, conn, "crew_id", crew_id)
        require_link(_LINKS, conn, "kit_id", kit_id)
        sequence = choose_sequence(plan, sequence, code="erection_sequence_taken")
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
            actor,
            "erection.step_add",
            "erection_plan",
            plan_id,
            {"step_id": step_id, "sequence": sequence, "weight_bp": weight_bp},
        )
        return step_row(conn, step_id)
