"""Erection plans and steps: creation, weights, sequence guards."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.erection import add_step, create_plan, get_plan, list_plans
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database


def _plan(db: Database) -> int:
    plan = create_plan(
        db,
        actor="sam",
        name="North elevation",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 13),
    )
    return int(plan["id"])


def test_create_plan_and_steps_progress_weights(db: Database) -> None:
    plan_id = _plan(db)
    add_step(
        db,
        actor="sam",
        plan_id=plan_id,
        title="Base out",
        kind="base",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 3),
        weight_bp=2500,
    )
    add_step(
        db,
        actor="sam",
        plan_id=plan_id,
        title="Lifts",
        kind="lifts",
        planned_start=date(2026, 2, 4),
        planned_end=date(2026, 2, 10),
        weight_bp=7500,
        hold_point=True,
    )
    plan = get_plan(db, plan_id, as_of=date(2026, 2, 5))
    assert plan["reference"].startswith("ERE-")
    assert plan["total_weight_bp"] == 10_000
    assert plan["progress_bp"] == 0
    assert plan["overdue_steps"] == 1
    assert [s["sequence"] for s in plan["steps"]] == [1, 2]
    assert len(list_plans(db, status="draft")) == 1


def test_step_guards(db: Database) -> None:
    plan_id = _plan(db)
    with pytest.raises(ValidationError):
        add_step(
            db,
            actor="sam",
            plan_id=plan_id,
            title="X",
            planned_start=date(2026, 2, 2),
            planned_end=date(2026, 2, 3),
            weight_bp=0,
        )
    add_step(
        db,
        actor="sam",
        plan_id=plan_id,
        title="Base",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 3),
        weight_bp=5000,
        sequence=1,
    )
    with pytest.raises(ConflictError):
        add_step(
            db,
            actor="sam",
            plan_id=plan_id,
            title="Again",
            planned_start=date(2026, 2, 2),
            planned_end=date(2026, 2, 3),
            weight_bp=5000,
            sequence=1,
        )
    with pytest.raises(NotFoundError):
        create_plan(
            db,
            actor="sam",
            name="Bad links",
            planned_start=date(2026, 2, 2),
            planned_end=date(2026, 2, 3),
            hire_id=999,
        )
