"""Metrics compliance section."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.compliance import create_obligation
from standfast.store import Database


def test_metrics_compliance(db: Database, actor: str) -> None:
    create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Plant cover",
        owner="ops",
        due_on=date(2026, 12, 20),
    )
    create_obligation(
        db,
        actor=actor,
        kind="policy_review",
        title="RAMS review",
        owner="safety",
        due_on=date(2027, 1, 10),
    )
    result = collect_metrics(db, as_of=date(2026, 12, 25))
    section = result["compliance"]
    assert section["by_status"] == {"open": 2, "completed": 0, "cancelled": 0}
    assert section["overdue"] == 1
    assert section["due_soon"] == 1
    assert section["next_due_on"] == "2026-12-20"
