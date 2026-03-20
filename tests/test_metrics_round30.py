"""Metrics and KPIs for investigations."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.incidents import record_incident
from standfast.investigations import open_investigation
from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.store import Database


def test_round30_metrics_and_kpis(db: Database, actor: str) -> None:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 20),
        severity="moderate",
        description="Board slipped",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, 20),
    )
    open_investigation(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        title="Board slip investigation",
        lead_investigator="lee",
        opened_on=date(2026, 12, 21),
        due_on=date(2027, 1, 4),
    )
    metrics = collect_metrics(db, as_of=date(2027, 1, 10))
    assert metrics["investigations"]["live_investigations"] == 1
    assert metrics["investigations"]["overdue_investigations"] == 1
    assert metrics["investigations"]["by_status"]["open"] == 1
    assert len(KPI_KEYS) == 56
    snapshot = capture_snapshot(db, actor=actor, as_of=date(2027, 1, 10))
    values = {key: row["value"] for key, row in snapshot["values"].items()}
    assert values["overdue_investigations"] == 1
    assert values["investigation_signoff_rate_bp"] is None
