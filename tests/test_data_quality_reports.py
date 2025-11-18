"""Data-quality summary, trend and persistent violations."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer, update_customer
from standfast.data_quality import create_rule, run_rules
from standfast.data_quality_reports import (
    data_quality_summary,
    data_quality_trend,
    persistent_violations,
)
from standfast.store import Database


def _setup(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="No Email Ltd")
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Customers have email",
        check_kind="customer_missing_email",
        severity="error",
    )
    return int(customer["id"])


def test_summary_without_runs_is_honest(db: Database, actor: str) -> None:
    summary = data_quality_summary(db)
    assert summary["rules_total"] == 0
    assert summary["latest_run"] is None
    assert data_quality_trend(db) == []
    persistent = persistent_violations(db, runs=3)
    assert persistent["runs_considered"] == 0
    assert persistent["persistent"] == []


def test_trend_shows_fix_as_drop(db: Database, actor: str) -> None:
    customer_id = _setup(db, actor)
    run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    run_rules(db, actor=actor, run_on=date(2026, 12, 28))
    update_customer(db, actor=actor, customer_id=customer_id, email="a@example.com")
    run_rules(db, actor=actor, run_on=date(2026, 12, 29))
    trend = data_quality_trend(db)
    assert [r["violation_count"] for r in trend] == [1, 1, 0]
    assert [r["violation_delta"] for r in trend] == [None, 0, -1]
    summary = data_quality_summary(db)
    assert summary["latest_run"]["violation_count"] == 0
    assert summary["latest_violations_by_rule"] == []


def test_persistent_violations(db: Database, actor: str) -> None:
    _setup(db, actor)
    for day in (27, 28, 29):
        run_rules(db, actor=actor, run_on=date(2026, 12, day))
    result = persistent_violations(db, runs=3)
    assert result["runs_considered"] == 3
    assert len(result["persistent"]) == 1
    row = result["persistent"][0]
    assert row["entity_kind"] == "customer"
    assert row["entity_reference"] == "No Email Ltd"
    assert row["runs_flagged"] == 3
    assert row["rule_codes"] == "customer-email"
