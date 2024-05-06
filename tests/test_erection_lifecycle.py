"""Erection lifecycle: weights, sequence, hold points, delays."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.erection import add_step, create_plan, get_plan
from standfast.erection_lifecycle import (
    activate_plan,
    cancel_plan,
    complete_plan,
    complete_step,
    skip_step,
    start_step,
)
from standfast.errors import ConflictError, ValidationError
from standfast.store import Database


def _active_plan(db: Database) -> tuple[int, list[int]]:
    plan = create_plan(
        db,
        actor="sam",
        name="North elevation",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 13),
    )
    plan_id = int(plan["id"])
    first = add_step(
        db,
        actor="sam",
        plan_id=plan_id,
        title="Base",
        kind="base",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 3),
        weight_bp=4000,
    )
    second = add_step(
        db,
        actor="sam",
        plan_id=plan_id,
        title="Lifts + inspection",
        kind="inspection",
        planned_start=date(2026, 2, 4),
        planned_end=date(2026, 2, 10),
        weight_bp=6000,
        hold_point=True,
    )
    activate_plan(db, actor="sam", plan_id=plan_id, as_of=date(2026, 2, 2))
    return plan_id, [int(first["id"]), int(second["id"])]


def test_activate_requires_exact_weights(db: Database) -> None:
    plan = create_plan(
        db,
        actor="sam",
        name="Short",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 13),
    )
    add_step(
        db,
        actor="sam",
        plan_id=int(plan["id"]),
        title="Base",
        planned_start=date(2026, 2, 2),
        planned_end=date(2026, 2, 3),
        weight_bp=9000,
    )
    with pytest.raises(ConflictError) as exc:
        activate_plan(db, actor="sam", plan_id=int(plan["id"]))
    assert exc.value.code == "erection_weights_not_10000"


def test_sequence_hold_point_and_progress(db: Database) -> None:
    plan_id, (first, second) = _active_plan(db)
    with pytest.raises(ConflictError):
        start_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 2))
    start_step(db, actor="sam", step_id=first, as_of=date(2026, 2, 2))
    complete_step(db, actor="sam", step_id=first, as_of=date(2026, 2, 3))
    assert get_plan(db, plan_id)["progress_bp"] == 4000
    start_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 4))
    with pytest.raises(ConflictError) as exc:
        complete_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 9))
    assert exc.value.code == "erection_hold_point_signoff_required"
    with pytest.raises(ConflictError):
        complete_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 9), signoff_by="sam")
    with pytest.raises(ValidationError):
        complete_step(db, actor="sam", step_id=second, as_of=date(2026, 2, 12), signoff_by="jo")
    done = complete_step(
        db,
        actor="sam",
        step_id=second,
        as_of=date(2026, 2, 12),
        signoff_by="jo",
        delay_reason="High winds",
    )
    assert done["signoff_by"] == "jo"
    completed = complete_plan(db, actor="sam", plan_id=plan_id, as_of=date(2026, 2, 12))
    assert completed["status"] == "completed"
    assert completed["progress_bp"] == 10_000


def test_skip_and_cancel(db: Database) -> None:
    plan_id, (first, second) = _active_plan(db)
    with pytest.raises(ConflictError):
        skip_step(db, actor="sam", step_id=second, reason="No")
    skipped = skip_step(db, actor="sam", step_id=first, reason="Base already in")
    assert skipped["status"] == "skipped"
    cancelled = cancel_plan(db, actor="sam", plan_id=plan_id, reason="Job shelved")
    assert cancelled["status"] == "cancelled"
    assert cancelled["resolved_bp"] == 4000
