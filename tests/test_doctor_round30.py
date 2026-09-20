"""Doctor checks for investigations (80 total)."""

from __future__ import annotations

from datetime import date

from standfast.doctor import doctor_report
from standfast.incidents import record_incident
from standfast.investigations import open_investigation
from standfast.store import Database

NAMES = {
    "investigation_lifecycle_coherence",
    "investigation_recommendation_links",
    "investigation_one_live_per_incident",
}


def test_doctor_investigation_checks_green(db: Database, actor: str) -> None:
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
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    checks = {check["name"]: check for check in report["checks"]}
    assert set(checks) >= NAMES
    for name in NAMES:
        assert checks[name]["status"] == "ok", checks[name]
