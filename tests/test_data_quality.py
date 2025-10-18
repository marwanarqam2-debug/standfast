"""Data-quality rules: creation, standard catalogue, stored runs."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.data_quality import (
    create_rule,
    get_run,
    install_standard_rules,
    list_rules,
    list_runs,
    run_rules,
    set_rule_enabled,
)
from standfast.errors import ConflictError, ValidationError
from standfast.store import Database

RUN_ON = date(2026, 12, 27)


def test_create_rule_validation(db: Database, actor: str) -> None:
    rule = create_rule(
        db,
        actor=actor,
        code="Customer-Email",
        name="Customers have email",
        check_kind="customer_missing_email",
        severity="error",
    )
    assert rule["code"] == "customer-email"
    assert rule["reference"] == "DQR-000001"
    assert rule["entity_kind"] == "customer"
    with pytest.raises(ConflictError):
        create_rule(
            db,
            actor=actor,
            code="customer-email",
            name="Again",
            check_kind="customer_missing_phone",
        )
    with pytest.raises(ValidationError):
        create_rule(
            db,
            actor=actor,
            code="bad code!",
            name="Bad",
            check_kind="customer_missing_email",
        )
    with pytest.raises(ValidationError):
        create_rule(
            db,
            actor=actor,
            code="stale",
            name="Stale",
            check_kind="stale_draft_hire",
        )
    with pytest.raises(ValidationError):
        create_rule(
            db,
            actor=actor,
            code="email2",
            name="Email",
            check_kind="customer_missing_email",
            threshold_days=5,
        )


def test_run_stores_violations_exactly(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="No Email Ltd")
    create_customer(db, actor=actor, name="Has Email", email="a@example.com")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        weekly_hire_rate_cents=500,
    )
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Customers have email",
        check_kind="customer_missing_email",
        severity="error",
    )
    create_rule(
        db,
        actor=actor,
        code="component-cost",
        name="Components priced",
        check_kind="component_zero_replacement_cost",
        severity="critical",
    )
    run = run_rules(db, actor=actor, run_on=RUN_ON)
    assert run["reference"] == "DQRUN-000001"
    assert run["rules_evaluated"] == 2
    assert run["violation_count"] == 2
    assert run["critical_count"] == 1
    assert run["error_count"] == 1
    violations = {(v["entity_kind"], v["entity_reference"]) for v in run["violations"]}
    assert violations == {("customer", "No Email Ltd"), ("component", "TUBE-48")}
    # critical sorts first
    assert run["violations"][0]["severity"] == "critical"
    assert get_run(db, int(run["id"]))["violation_count"] == 2
    assert len(list_runs(db)) == 1


def test_disabled_rule_not_evaluated(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="No Email Ltd")
    rule = create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Customers have email",
        check_kind="customer_missing_email",
    )
    set_rule_enabled(db, actor=actor, rule_id=int(rule["id"]), enabled=False)
    run = run_rules(db, actor=actor, run_on=RUN_ON)
    assert run["rules_evaluated"] == 0
    assert run["violation_count"] == 0
    assert list_rules(db, enabled=False)[0]["code"] == "customer-email"


def test_install_standard_rules_idempotent(db: Database, actor: str) -> None:
    first = install_standard_rules(db, actor=actor)
    assert len(first["created"]) == 9
    assert first["already_present"] == []
    second = install_standard_rules(db, actor=actor)
    assert second["created"] == []
    assert len(second["already_present"]) == 9
    assert len(list_rules(db)) == 9


def test_stale_draft_threshold(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at) VALUES"
            " ('H-000001', ?, 'draft', '2026-11-01', '2026-11-08', ?,"
            " '2026-11-01T00:00:00+00:00')",
            (int(customer["id"]), actor),
        )
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at) VALUES"
            " ('H-000002', ?, 'draft', '2026-12-20', '2026-12-27', ?,"
            " '2026-12-20T00:00:00+00:00')",
            (int(customer["id"]), actor),
        )
    create_rule(
        db,
        actor=actor,
        code="stale-hire",
        name="Draft hires not stale",
        check_kind="stale_draft_hire",
        threshold_days=30,
    )
    run = run_rules(db, actor=actor, run_on=RUN_ON)
    assert run["violation_count"] == 1
    violation = run["violations"][0]
    assert violation["entity_reference"] == "H-000001"
    assert violation["observed_value"] == 56
