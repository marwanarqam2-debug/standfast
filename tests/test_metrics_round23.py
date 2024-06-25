"""Metrics sections for testing, fleet and requests."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component
from standfast.store import Database
from standfast.testing import create_regime, record_test

DAY = date(2026, 12, 25)


def test_testing_metrics_section(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    regime = create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=10,
        quantity_failed=2,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
    )
    metrics = collect_metrics(db, as_of=DAY)
    testing = metrics["testing"]
    assert testing["by_status"] == {"active": 1, "retired": 0}
    assert testing["batch_tests"] == 1
    assert testing["units_tested"] == 10
    assert testing["units_failed"] == 2
    assert testing["units_quarantined"] == 2
    assert testing["tests_last_30_days"] == 1
