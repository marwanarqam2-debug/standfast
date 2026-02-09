"""Metrics sections for programmes, waivers and load checks."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.store import Database


def test_round29_metrics_sections(db: Database) -> None:
    metrics = collect_metrics(db, as_of=date(2027, 1, 20))
    assert metrics["programmes"]["active_programmes"] == 0
    assert metrics["programmes"]["late_open_phases"] == 0
    assert metrics["waivers"]["active_waivers"] == 0
    assert metrics["waivers"]["premium_cents"] == 0
    assert metrics["load_checks"]["checks"] == 0
    assert metrics["load_checks"]["failing_checks"] == 0


def test_round29_kpis(db: Database) -> None:
    from standfast.kpi import KPI_KEYS, capture_snapshot

    assert len(KPI_KEYS) == 53
    snapshot = capture_snapshot(db, actor="sam", as_of=date(2027, 1, 20))
    values = {key: row["value"] for key, row in snapshot["values"].items()}
    assert values["active_programmes"] == 0
    assert values["late_open_phases"] == 0
    assert values["waiver_loss_ratio_bp"] is None
