"""Export includes investigation entities, never the audit log."""

from __future__ import annotations

from datetime import date

from standfast.data_export import export_json
from standfast.incidents import record_incident
from standfast.investigation_actions import add_recommendation
from standfast.investigations import add_evidence, open_investigation
from standfast.store import Database


def test_export_investigations(db: Database, actor: str) -> None:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 20),
        severity="moderate",
        description="Board slipped",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, 20),
    )
    investigation = open_investigation(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        title="Board slip investigation",
        lead_investigator="lee",
        opened_on=date(2026, 12, 21),
        due_on=date(2027, 1, 4),
    )
    investigation_id = int(investigation["id"])
    add_evidence(
        db,
        actor=actor,
        investigation_id=investigation_id,
        kind="photo",
        description="Toe boards missing",
        collected_by="lee",
        collected_on=date(2026, 12, 21),
    )
    add_recommendation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        description="Fit toe boards",
        owner="pat",
        due_on=date(2027, 1, 10),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 171
    assert "audit_log" not in envelope["counts"]
    assert envelope["counts"]["incident_investigations"] == 1
    assert envelope["counts"]["investigation_evidence"] == 1
    assert envelope["counts"]["investigation_recommendations"] == 1
    exported = envelope["entities"]["incident_investigations"][0]
    assert exported["reference"] == "INVG-000001"
    assert exported["lead_investigator"] == "lee"
