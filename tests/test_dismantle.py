"""Dismantle plans: recovery snapshot, reverse steps, variance."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.dismantle import create_plan, get_plan, list_plans
from standfast.errors import StateError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database

START = date(2026, 2, 2)
END = date(2026, 2, 13)


def seed_hire(db: Database, actor: str, *, dispatch: bool = True) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-1",
        name="Board",
        category="board",
        stock_total=100,
        weekly_hire_rate_cents=500,
        replacement_cost_cents=3000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=40)
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-1", quantity=20)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    if dispatch:
        dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def make_plan(db: Database, actor: str, hire_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "name": "Strike north elevation",
        "hire_id": hire_id,
        "planned_start": START,
        "planned_end": END,
    }
    kwargs.update(overrides)
    return create_plan(db, **kwargs)  # type: ignore[arg-type]


def test_create_plan_snapshots_outstanding(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    plan = make_plan(db, actor, hire_id)
    assert plan["reference"] == f"DIS-{plan['id']:06d}"
    assert plan["status"] == "draft"
    lines = {line["sku"]: line for line in plan["recovery_lines"]}
    assert lines["TUBE-48"]["issued_quantity"] == 40
    assert lines["TUBE-48"]["forecast_quantity"] == 40
    assert lines["BOARD-1"]["issued_quantity"] == 20
    assert plan["recovery"]["issued_quantity"] == 60
    assert plan["recovery"]["recorded_lines"] == 0
    assert [row["id"] for row in list_plans(db, status="draft")] == [plan["id"]]
    assert get_plan(db, int(plan["id"]))["hire_reference"] == plan["hire_reference"]


def test_create_plan_refuses_draft_hire(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    with pytest.raises(StateError) as exc:
        make_plan(db, actor, int(hire["id"]))
    assert exc.value.code == "dismantle_hire_not_live"


def test_add_steps_and_forecast(db: Database, actor: str) -> None:
    from standfast.dismantle import add_step, set_forecast
    from standfast.errors import ConflictError, ValidationError

    hire_id = seed_hire(db, actor)
    plan = make_plan(db, actor, hire_id)
    step = add_step(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        title="Strike guardrails",
        kind="guardrails",
        planned_start=START,
        planned_end=date(2026, 2, 3),
        weight_bp=4000,
    )
    assert step["sequence"] == 1
    with pytest.raises(ConflictError) as exc:
        add_step(
            db,
            actor=actor,
            plan_id=int(plan["id"]),
            title="Again",
            planned_start=START,
            planned_end=END,
            weight_bp=1000,
            sequence=1,
        )
    assert exc.value.code == "dismantle_sequence_taken"
    updated = set_forecast(
        db, actor=actor, plan_id=int(plan["id"]), sku="TUBE-48", forecast_quantity=38
    )
    line = {row["sku"]: row for row in updated["recovery_lines"]}["TUBE-48"]
    assert line["forecast_quantity"] == 38
    with pytest.raises(ValidationError) as exc:
        set_forecast(db, actor=actor, plan_id=int(plan["id"]), sku="TUBE-48", forecast_quantity=41)
    assert exc.value.code == "dismantle_forecast_exceeds_issued"


def test_reverse_erection_steps(db: Database, actor: str) -> None:
    from standfast.dismantle import reverse_erection_steps
    from standfast.erection import add_step as erection_add_step
    from standfast.erection import create_plan as erection_create_plan
    from standfast.errors import ConflictError

    hire_id = seed_hire(db, actor)
    erection = erection_create_plan(
        db,
        actor=actor,
        name="Build",
        hire_id=hire_id,
        planned_start=date(2026, 1, 5),
        planned_end=date(2026, 1, 9),
    )
    erection_add_step(
        db,
        actor=actor,
        plan_id=int(erection["id"]),
        title="Base out",
        kind="base",
        planned_start=date(2026, 1, 5),
        planned_end=date(2026, 1, 6),
        weight_bp=3000,
    )
    erection_add_step(
        db,
        actor=actor,
        plan_id=int(erection["id"]),
        title="Guardrails",
        kind="guardrails",
        planned_start=date(2026, 1, 8),
        planned_end=date(2026, 1, 9),
        weight_bp=7000,
    )
    plan = make_plan(db, actor, hire_id, erection_plan_id=int(erection["id"]))
    reversed_plan = reverse_erection_steps(db, actor=actor, plan_id=int(plan["id"]))
    titles = [step["title"] for step in reversed_plan["steps"]]
    assert titles == ["Strike: Guardrails", "Strike: Base out"]
    assert reversed_plan["total_weight_bp"] == 10_000
    with pytest.raises(ConflictError) as exc:
        reverse_erection_steps(db, actor=actor, plan_id=int(plan["id"]))
    assert exc.value.code == "dismantle_steps_exist"


def active_plan(db: Database, actor: str) -> dict:
    from standfast.dismantle import add_step
    from standfast.dismantle_lifecycle import activate_plan

    hire_id = seed_hire(db, actor)
    plan = make_plan(db, actor, hire_id)
    add_step(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        title="Strike guardrails",
        kind="guardrails",
        planned_start=START,
        planned_end=date(2026, 2, 3),
        weight_bp=4000,
    )
    add_step(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        title="Strike standards",
        kind="standards",
        planned_start=date(2026, 2, 4),
        planned_end=END,
        weight_bp=6000,
    )
    return activate_plan(db, actor=actor, plan_id=int(plan["id"]), as_of=START)


def test_lifecycle_sequence_and_completion(db: Database, actor: str) -> None:
    from standfast.dismantle_lifecycle import (
        complete_plan,
        complete_step,
        record_recovery,
        start_step,
    )
    from standfast.errors import ConflictError, ValidationError

    plan = active_plan(db, actor)
    first, second = plan["steps"]
    with pytest.raises(ConflictError) as exc:
        start_step(db, actor=actor, step_id=int(second["id"]), as_of=START)
    assert exc.value.code == "dismantle_step_blocked"
    start_step(db, actor=actor, step_id=int(first["id"]), as_of=START)
    with pytest.raises(ValidationError) as exc:
        complete_step(db, actor=actor, step_id=int(first["id"]), as_of=date(2026, 2, 5))
    assert exc.value.code == "dismantle_delay_reason_required"
    complete_step(
        db,
        actor=actor,
        step_id=int(first["id"]),
        as_of=date(2026, 2, 5),
        delay_reason="wind",
    )
    start_step(db, actor=actor, step_id=int(second["id"]), as_of=date(2026, 2, 5))
    complete_step(db, actor=actor, step_id=int(second["id"]), as_of=END)
    with pytest.raises(ConflictError) as exc:
        complete_plan(db, actor=actor, plan_id=int(plan["id"]), as_of=END)
    assert exc.value.code == "dismantle_recovery_unrecorded"
    with pytest.raises(ValidationError) as exc:
        record_recovery(
            db,
            actor=actor,
            plan_id=int(plan["id"]),
            sku="TUBE-48",
            recovered_quantity=39,
            damaged_quantity=1,
            lost_quantity=1,
        )
    assert exc.value.code == "dismantle_recovery_exceeds_issued"
    updated = record_recovery(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        sku="TUBE-48",
        recovered_quantity=37,
        damaged_quantity=2,
        lost_quantity=1,
        recorded_on=END,
    )
    line = {row["sku"]: row for row in updated["recovery_lines"]}["TUBE-48"]
    assert line["accounted_quantity"] == 40
    assert line["variance_quantity"] == -3
    assert line["shortfall_quantity"] == 0
    record_recovery(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        sku="BOARD-1",
        recovered_quantity=18,
        damaged_quantity=0,
        lost_quantity=0,
        recorded_on=END,
    )
    completed = complete_plan(db, actor=actor, plan_id=int(plan["id"]), as_of=END)
    assert completed["status"] == "completed"
    assert completed["recovery"]["recovered_quantity"] == 55
    assert completed["recovery"]["shortfall_quantity"] == 2
    assert completed["progress_bp"] == 10_000


def test_dismantle_reports(db: Database, actor: str) -> None:
    from standfast.dismantle_lifecycle import record_recovery
    from standfast.dismantle_reports import dismantle_recovery, dismantle_summary

    plan = active_plan(db, actor)
    record_recovery(
        db,
        actor=actor,
        plan_id=int(plan["id"]),
        sku="TUBE-48",
        recovered_quantity=35,
        damaged_quantity=2,
        lost_quantity=1,
        recorded_on=END,
    )
    rows = dismantle_recovery(db, as_of=END)
    assert len(rows) == 1
    assert rows[0]["shortfall_quantity"] == 2
    assert rows[0]["variance_quantity"] == -5
    summary = dismantle_summary(db, as_of=date(2026, 2, 20))
    assert summary["counts"]["active"] == 1
    assert summary["overdue_active"] == 1
    assert summary["issued_quantity"] == 60
    assert summary["recovered_quantity"] == 35
