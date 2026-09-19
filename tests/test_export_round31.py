"""Export entities for approvals, data quality and rostering."""

from __future__ import annotations

from datetime import date

from standfast.approvals import create_chain
from standfast.catalogue import create_customer
from standfast.data_export import export_json
from standfast.data_quality import create_rule, run_rules
from standfast.roster import create_pattern, create_period
from standfast.store import Database


def test_round31_entities_exported(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager"],
        requested_on=date(2026, 12, 27),
        expires_on=date(2027, 1, 10),
        amount_cents=500_000,
    )
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Email",
        check_kind="customer_missing_email",
    )
    run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    create_pattern(
        db,
        actor=actor,
        code="DAY",
        name="Day",
        start_time="07:00",
        end_time="17:00",
    )
    create_period(
        db,
        actor=actor,
        name="Week 1",
        starts_on=date(2027, 1, 4),
        ends_on=date(2027, 1, 10),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert "audit_log" not in envelope["counts"]
    for entity in (
        "approval_chains",
        "approval_steps",
        "approval_delegations",
        "data_quality_rules",
        "data_quality_runs",
        "data_quality_violations",
        "roster_periods",
        "shift_patterns",
        "roster_assignments",
    ):
        assert entity in envelope["counts"], entity
    assert envelope["counts"]["approval_chains"] == 1
    assert envelope["counts"]["data_quality_violations"] == 1


def test_approval_steps_nested(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager", "named:jo"],
        requested_on=date(2026, 12, 27),
        expires_on=date(2027, 1, 10),
        amount_cents=500_000,
    )
    envelope = export_json(db, actor=actor)
    chains = envelope["entities"]["approval_chains"]
    assert len(chains[0]["steps"]) == 2
    assert "approval_steps" not in envelope["entities"]
    assert envelope["counts"]["approval_steps"] == 2


def test_data_quality_violations_nested(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="No Email Ltd")
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Email",
        check_kind="customer_missing_email",
    )
    run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    envelope = export_json(db, actor=actor)
    runs = envelope["entities"]["data_quality_runs"]
    assert len(runs[0]["violations"]) == 1
    assert "data_quality_violations" not in envelope["entities"]


def test_roster_assignments_nested(db: Database, actor: str) -> None:
    create_period(
        db,
        actor=actor,
        name="Week 1",
        starts_on=date(2027, 1, 4),
        ends_on=date(2027, 1, 10),
    )
    envelope = export_json(db, actor=actor)
    periods = envelope["entities"]["roster_periods"]
    assert periods[0]["assignments"] == []
    assert "roster_assignments" not in envelope["entities"]
