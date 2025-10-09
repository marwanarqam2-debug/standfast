"""KPI registry includes audit and simulation keys (35 KPIs)."""

from __future__ import annotations

from datetime import date

from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.store import Database


def test_audit_simulation_kpis(db: Database, actor: str) -> None:
    assert len(KPI_KEYS) == 46
    for key in ("segregation_findings", "dormant_actors_90d", "simulation_runs_30d"):
        assert key in KPI_KEYS
    snapshot = capture_snapshot(db, actor=actor, as_of=date(2026, 3, 2))
    values = {key: row["value"] for key, row in snapshot["values"].items()}
    assert values["segregation_findings"] == 0
    assert values["dormant_actors_90d"] == 0
    assert values["simulation_runs_30d"] == 0
