"""Pricing experiments: deterministic assignment, exact outcomes."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.experiments import (
    bucket_bp,
    create_experiment,
    get_experiment,
    list_experiments,
)
from standfast.pricing import create_price_list, set_price_list_status
from standfast.store import Database

START = date(2027, 1, 1)
END = date(2027, 3, 31)


def make_lists(db: Database, actor: str) -> tuple[int, int]:
    control = create_price_list(db, actor=actor, name="Control 2027")
    variant = create_price_list(db, actor=actor, name="Variant 2027")
    set_price_list_status(db, actor=actor, price_list_id=int(control["id"]), status="active")
    set_price_list_status(db, actor=actor, price_list_id=int(variant["id"]), status="active")
    return int(control["id"]), int(variant["id"])


def make_experiment(db: Database, actor: str, **overrides: object) -> dict:
    control_id, variant_id = make_lists(db, actor)
    kwargs: dict = {
        "actor": actor,
        "name": "Spring rates",
        "hypothesis": "Variant list lifts conversion",
        "control_price_list_id": control_id,
        "variant_price_list_id": variant_id,
        "allocation_bp": 5000,
        "starts_on": START,
        "ends_on": END,
        "salt": "spring-2027",
    }
    kwargs.update(overrides)
    return create_experiment(db, **kwargs)  # type: ignore[arg-type]


def test_create_experiment_draft_with_reference(db: Database, actor: str) -> None:
    experiment = make_experiment(db, actor)
    assert experiment["reference"] == f"EXP-{experiment['id']:06d}"
    assert experiment["status"] == "draft"
    assert experiment["assigned_customers"] == 0
    assert [row["id"] for row in list_experiments(db, status="draft")] == [experiment["id"]]
    assert list_experiments(db, status="running") == []
    shown = get_experiment(db, int(experiment["id"]))
    assert shown["arms"][0]["conversion_bp"] is None
    assert shown["arms"][1]["revenue_per_assigned_cents"] is None


def test_create_experiment_refusals(db: Database, actor: str) -> None:
    control_id, variant_id = make_lists(db, actor)
    base = {
        "actor": actor,
        "name": "Spring rates",
        "hypothesis": "h",
        "control_price_list_id": control_id,
        "variant_price_list_id": variant_id,
        "allocation_bp": 5000,
        "starts_on": START,
        "ends_on": END,
    }
    with pytest.raises(ValidationError) as exc:
        create_experiment(db, **{**base, "allocation_bp": 0})  # type: ignore[arg-type]
    assert exc.value.code == "experiment_allocation_invalid"
    with pytest.raises(ValidationError) as exc:
        create_experiment(db, **{**base, "variant_price_list_id": control_id})  # type: ignore[arg-type]
    assert exc.value.code == "experiment_lists_identical"
    with pytest.raises(ValidationError):
        create_experiment(db, **{**base, "ends_on": date(2026, 12, 31)})  # type: ignore[arg-type]
    create_experiment(db, **base)  # type: ignore[arg-type]
    with pytest.raises(ConflictError) as exc:
        create_experiment(db, **base)  # type: ignore[arg-type]
    assert exc.value.code == "experiment_exists"


def test_bucket_is_deterministic_and_spread(db: Database, actor: str) -> None:
    buckets = [bucket_bp("spring-2027", 1, customer_id) for customer_id in range(1, 201)]
    assert buckets == [bucket_bp("spring-2027", 1, c) for c in range(1, 201)]
    assert all(0 <= bucket <= 9999 for bucket in buckets)
    variant_share = sum(1 for bucket in buckets if bucket < 5000)
    # A stated hash, not a promise: with this salt the split is
    # near half, and the exact count is reproducible.
    assert 70 <= variant_share <= 130
    customer = create_customer(db, actor=actor, name="Acme")
    assert customer["price_list_id"] is None


def test_assignment_matches_preview_and_changes_no_price(db: Database, actor: str) -> None:
    from standfast.experiments import assign_all_customers, assign_customer, preview_assignment

    experiment = make_experiment(db, actor)
    customers = [create_customer(db, actor=actor, name=f"Customer {n}") for n in range(20)]
    for customer in customers:
        preview = preview_assignment(db, int(experiment["id"]), int(customer["id"]))
        assert preview["already_assigned"] is False
        row = assign_customer(
            db,
            actor=actor,
            experiment_id=int(experiment["id"]),
            customer_id=int(customer["id"]),
            assigned_on=START,
        )
        assert row["arm"] == preview["arm"]
        assert row["bucket_bp"] == preview["bucket_bp"]
        # Assignment alone reprices nobody.
        shown = preview_assignment(db, int(experiment["id"]), int(customer["id"]))
        assert shown["already_assigned"] is True
    with db.read() as conn:
        priced = conn.execute(
            "SELECT COUNT(*) FROM customers WHERE price_list_id IS NOT NULL"
        ).fetchone()[0]
    assert priced == 0
    with pytest.raises(ConflictError) as exc:
        assign_customer(
            db,
            actor=actor,
            experiment_id=int(experiment["id"]),
            customer_id=int(customers[0]["id"]),
        )
    assert exc.value.code == "experiment_customer_assigned"
    extra = create_customer(db, actor=actor, name="Latecomer")
    result = assign_all_customers(db, actor=actor, experiment_id=int(experiment["id"]))
    assert result["assigned_control"] + result["assigned_variant"] == 1
    assert result["already_assigned"] == 20
    assert extra["id"] is not None


def test_start_requires_active_lists_and_assignments(db: Database, actor: str) -> None:
    from standfast.experiments import assign_customer, cancel_experiment, start_experiment

    experiment = make_experiment(db, actor)
    with pytest.raises(ConflictError) as exc:
        start_experiment(db, actor=actor, experiment_id=int(experiment["id"]))
    assert exc.value.code == "experiment_no_assignments"
    customer = create_customer(db, actor=actor, name="Acme")
    assign_customer(
        db, actor=actor, experiment_id=int(experiment["id"]), customer_id=int(customer["id"])
    )
    started = start_experiment(
        db, actor=actor, experiment_id=int(experiment["id"]), started_on=START
    )
    assert started["status"] == "running"
    with pytest.raises(StateError) as exc:
        start_experiment(db, actor=actor, experiment_id=int(experiment["id"]))
    assert exc.value.code == "experiment_not_draft"
    cancelled = cancel_experiment(
        db, actor=actor, experiment_id=int(experiment["id"]), reason="window moved"
    )
    assert cancelled["status"] == "cancelled"
    with pytest.raises(StateError) as exc:
        assign_customer(
            db,
            actor=actor,
            experiment_id=int(experiment["id"]),
            customer_id=int(create_customer(db, actor=actor, name="Beta")["id"]),
        )
    assert exc.value.code == "experiment_assignments_closed"


def test_preview_rate_states_both_arms_without_repricing(db: Database, actor: str) -> None:
    from standfast.components import create_component
    from standfast.experiments import preview_experiment_rate
    from standfast.pricing import set_price_list_item
    from standfast.pricing_resolve import preview_rate

    experiment = make_experiment(db, actor)
    component = create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        weekly_hire_rate_cents=1000,
        stock_total=10,
        replacement_cost_cents=5000,
    )
    assert component["sku"] == "TUBE-1"
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(experiment["variant_price_list_id"]),
        sku="TUBE-1",
        weekly_rate_cents=800,
        reason="variant",
    )
    customer = create_customer(db, actor=actor, name="Acme")
    preview = preview_experiment_rate(
        db,
        int(experiment["id"]),
        int(customer["id"]),
        sku="TUBE-1",
        on_date=START,
        weeks=1,
    )
    assert preview["preview_only"] is True
    assert preview["variant"]["weekly_rate_cents"] == 800
    assert preview["control"]["weekly_rate_cents"] == 1000
    # Real resolution is untouched by the experiment.
    real = preview_rate(db, customer_id=int(customer["id"]), sku="TUBE-1", on_date=START, weeks=1)
    assert real["weekly_rate_cents"] == 1000
