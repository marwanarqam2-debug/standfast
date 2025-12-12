"""Investigation report document rendering."""

from __future__ import annotations

from datetime import date

from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.investigation import investigation_document
from standfast.incidents import record_incident
from standfast.investigation_actions import (
    add_recommendation,
)
from standfast.investigations import (
    add_evidence,
    conclude_investigation,
    open_investigation,
)
from standfast.store import Database


def test_investigation_document(db: Database, actor: str) -> None:
    assert len(DOCUMENT_KINDS) == 31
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
        title="Board slip <investigation>",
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
    conclude_investigation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        root_cause_category="procedure",
        root_cause_detail="Toe boards not fitted",
        findings_summary="Lift 3 lacked toe boards",
        concluded_on=date(2026, 12, 28),
    )
    document = investigation_document(db, investigation_id, issued_on=date(2026, 12, 29))
    assert document["kind"] == "investigation"
    text = render_document(document, format="text")
    assert "INVG-000001" in text
    assert "Toe boards missing" in text
    assert "procedure" in text
    html = render_document(document, format="html")
    assert "&lt;investigation&gt;" in html
