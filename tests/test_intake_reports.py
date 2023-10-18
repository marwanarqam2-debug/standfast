"""Intake summary and pending-ageing reports."""

from __future__ import annotations

from datetime import date, timedelta

from tests.test_intake import import_json, order, seed

from standfast.intake_accept import accept_order, reject_order
from standfast.intake_reports import intake_ageing, intake_summary
from standfast.store import Database


def test_summary_rates_state_denominators(db: Database, actor: str) -> None:
    empty = intake_summary(db)
    assert empty["acceptance_rate_bp"] is None
    assert empty["invalid_rate_bp"] is None
    customer_id = seed(db, actor)
    report = import_json(
        db,
        actor,
        [
            order("EDI-1", customer_id),
            order("EDI-2", customer_id),
            order("EDI-3", customer_id),
            order("EDI-4", 999),
        ],
    )
    accept_order(db, actor=actor, order_id=report["orders"][0]["id"])
    reject_order(db, actor=actor, order_id=report["orders"][1]["id"], reason="No")
    summary = intake_summary(db)
    assert summary["batches"] == 1 and summary["orders"] == 4
    assert summary["by_status"] == {
        "pending": 1,
        "accepted": 1,
        "rejected": 1,
        "duplicate": 0,
        "invalid": 1,
    }
    assert summary["decided"] == 2
    assert summary["acceptance_rate_bp"] == 5000
    assert summary["invalid_rate_bp"] == 2500
    assert summary["by_source"][0]["source_name"] == "acme-edi"
    assert summary["by_source"][0]["accepted"] == 1


def test_ageing_buckets(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id), order("EDI-2", customer_id)])
    today = date.today()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE intake_orders SET created_at = ? WHERE idempotency_key = 'EDI-2'",
            ((today - timedelta(days=40)).isoformat() + "T00:00:00+00:00",),
        )
    ageing = intake_ageing(db, as_of=today)
    assert ageing["pending"] == 2
    assert ageing["buckets"]["0_1_days"] == 1
    assert ageing["buckets"]["over_30_days"] == 1
    assert ageing["oldest_days"] == 40
    assert ageing["oldest"][0]["idempotency_key"] == "EDI-2"
    assert ageing["oldest"][0]["age_days"] == 40
