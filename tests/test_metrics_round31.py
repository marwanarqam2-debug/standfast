"""Metrics/KPI sections for approvals, data quality and rostering."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.approvals import create_chain
from standfast.catalogue import create_customer
from standfast.data_quality import create_rule, run_rules
from standfast.kpi import KPI_KEYS
from standfast.roster import create_period
from standfast.store import Database


def test_round31_sections(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager"],
        requested_on=date(2026, 12, 20),
        expires_on=date(2026, 12, 25),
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
    create_period(
        db,
        actor=actor,
        name="Week 1",
        starts_on=date(2027, 1, 4),
        ends_on=date(2027, 1, 10),
    )
    metrics = collect_metrics(db, as_of=date(2026, 12, 27))
    assert metrics["approvals"]["pending_chains"] == 1
    assert metrics["approvals"]["pending_past_expiry"] == 1
    assert metrics["data_quality"]["enabled_rules"] == 1
    assert metrics["data_quality"]["latest_run_violations"] == 1
    assert metrics["roster"]["draft_periods"] == 1
    assert len(KPI_KEYS) == 51
    assert {
        "pending_approvals_past_expiry",
        "latest_data_quality_violations",
        "published_roster_periods",
    } <= set(KPI_KEYS)
