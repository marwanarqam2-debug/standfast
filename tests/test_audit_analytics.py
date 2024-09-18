"""Audit analytics: actor activity, heatmap, segregation, dormancy."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.audit_analytics import (
    actor_activity,
    audit_summary,
    dormant_report,
    entity_heatmap,
    segregation_report,
)
from standfast.catalogue import create_component, create_customer
from standfast.errors import ValidationError
from standfast.store import Database


def seed(db: Database) -> None:
    create_customer(db, actor="alice", name="Acme", credit_limit_cents=1000)
    create_customer(db, actor="bob", name="Beta", credit_limit_cents=1000)
    create_component(
        db,
        actor="alice",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )


def plant(
    db: Database,
    actor: str,
    action: str,
    entity: str,
    entity_id: int | None,
    created_at: str,
    detail: str = "{}",
) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity_type, entity_id,"
            " detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (actor, action, entity, entity_id, detail, created_at),
        )


def test_actor_activity_counts_and_share(db: Database) -> None:
    seed(db)
    rows = actor_activity(db)
    by_actor = {row["actor"]: row for row in rows}
    assert by_actor["alice"]["mutations"] == 2
    assert by_actor["bob"]["mutations"] == 1
    assert by_actor["alice"]["share_bp"] == 6667
    assert by_actor["bob"]["share_bp"] == 3333
    assert rows[0]["actor"] == "alice"
    assert actor_activity(db, since=date(2999, 1, 1)) == []
    with pytest.raises(ValidationError):
        actor_activity(db, since=date(2026, 2, 1), until=date(2026, 1, 1))


def test_entity_heatmap_cells_and_totals(db: Database) -> None:
    seed(db)
    heat = entity_heatmap(db)
    totals = {row["entity_type"]: row for row in heat["totals"]}
    assert totals["customer"]["mutations"] == 2
    assert totals["customer"]["actors"] == 2
    assert sum(cell["mutations"] for cell in heat["cells"]) == 3
    assert all(len(cell["day"]) == 10 for cell in heat["cells"])


def test_segregation_report_finds_same_actor_pairs(db: Database) -> None:
    seed(db)
    assert segregation_report(db) == []
    # Pre-rule data: same actor submitted and approved one stocktake.
    plant(db, "alice", "stocktake.submit", "stocktake", 7, "2026-01-01T09:00:00")
    plant(db, "alice", "stocktake.approve", "stocktake", 7, "2026-01-02T09:00:00")
    # Different actors on another stocktake: no finding.
    plant(db, "alice", "stocktake.submit", "stocktake", 8, "2026-01-01T09:00:00")
    plant(db, "bob", "stocktake.approve", "stocktake", 8, "2026-01-02T09:00:00")
    # Journal periods key on the month in the detail JSON.
    plant(
        db,
        "carol",
        "journal.period_lock",
        "journal_period",
        None,
        "2026-02-01T09:00:00",
        '{"period_month": "2026-01"}',
    )
    plant(
        db,
        "carol",
        "journal.period_unlock",
        "journal_period",
        None,
        "2026-02-03T09:00:00",
        '{"period_month": "2026-01"}',
    )
    findings = segregation_report(db)
    assert len(findings) == 2
    stock = next(f for f in findings if f["entity_type"] == "stocktake")
    assert stock["actor"] == "alice"
    assert stock["entity_key"] == "7"
    assert stock["enforced_by_service"] is True
    journal = next(f for f in findings if f["entity_type"] == "journal_period")
    assert journal["entity_key"] == "2026-01"


def test_dormant_report_definitions(db: Database) -> None:
    seed(db)
    plant(db, "old-timer", "customer.create", "customer", 99, "2025-01-01T09:00:00")
    report = dormant_report(db, as_of=date(2026, 3, 2), days=90)
    assert report["cutoff"] == "2025-12-02"
    assert [row["actor"] for row in report["actors"]] == ["old-timer"]
    # Customers/components created just now are not dormant yet.
    assert report["customers"] == []
    assert report["components"] == []
    with pytest.raises(ValidationError):
        dormant_report(db, as_of=date(2026, 3, 2), days=0)


def test_dormant_customers_and_components(db: Database) -> None:
    seed(db)
    with db.transaction() as conn:
        conn.execute("UPDATE customers SET created_at = '2025-01-01T00:00:00' WHERE name = 'Acme'")
        conn.execute(
            "UPDATE components SET created_at = '2025-01-01T00:00:00' WHERE sku = 'TUBE-1'"
        )
    report = dormant_report(db, as_of=date(2026, 3, 2), days=90)
    assert [row["name"] for row in report["customers"]] == ["Acme"]
    assert [row["sku"] for row in report["components"]] == ["TUBE-1"]


def test_audit_summary_headline(db: Database) -> None:
    seed(db)
    summary = audit_summary(db, as_of=date(2026, 3, 2))
    assert summary["mutations"] == 3
    assert summary["actors"] == 2
    assert summary["segregation_findings"] == 0
    assert summary["dormant_actors_90d"] == 0
