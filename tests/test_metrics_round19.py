"""Metrics sections and the intake-pending KPI."""

from __future__ import annotations

from datetime import date

from tests.test_intake import import_json, order, seed

from standfast.analytics.metrics import collect_metrics
from standfast.kpi import capture_snapshot
from standfast.report_builder import create_definition
from standfast.report_run import run_definition
from standfast.store import Database


def test_metrics_round19_sections(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id), order("EDI-2", 999)])
    definition = create_definition(
        db, actor=actor, name="customers", spec={"entity": "customers", "columns": ["name"]}
    )
    run_definition(db, actor=actor, definition_id=int(definition["id"]))
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    metrics = collect_metrics(db, as_of=date(2026, 2, 1))
    assert metrics["intake"]["by_status"]["pending"] == 1
    assert metrics["intake"]["by_status"]["invalid"] == 1
    assert metrics["intake"]["batches"] == 1
    assert metrics["kpi"] == {"snapshots": 1, "latest_as_of": "2026-02-01", "thresholds": 0}
    assert metrics["reports"]["by_status"]["active"] == 1
    assert metrics["reports"]["runs"] == 1


def test_intake_pending_kpi_captured(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id)])
    snapshot = capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    assert snapshot["values"]["intake_pending"]["value"] == 1
