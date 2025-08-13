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
