"""Incident investigations: opening, evidence log, lifecycle."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.incidents import get_incident, record_incident, set_incident_status
from standfast.investigations import (
    add_evidence,
    get_investigation,
    list_investigations,
    open_investigation,
)
from standfast.store import Database

OCCURRED = date(2026, 12, 20)


def _incident(db: Database, actor: str) -> int:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=OCCURRED,
        severity="moderate",
        description="Board slipped on lift 3",
        reported_by="Jo Mercer",
        reported_on=OCCURRED,
        lost_time=True,
        lost_days=2,
    )
    return int(incident["id"])


def _open(db: Database, actor: str, incident_id: int) -> int:
    investigation = open_investigation(
        db,
        actor=actor,
        incident_id=incident_id,
        title="Board slip investigation",
        lead_investigator="lee",
        opened_on=date(2026, 12, 21),
        due_on=date(2027, 1, 4),
    )
    return int(investigation["id"])


def test_open_moves_incident_to_investigating(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    investigation = get_investigation(db, investigation_id)
    assert investigation["reference"] == "INVG-000001"
    assert investigation["status"] == "open"
    assert investigation["incident_reference"] == "INC-000001"
    assert investigation["evidence"] == []
    assert get_incident(db, incident_id)["status"] == "investigating"


def test_second_live_investigation_refused(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    _open(db, actor, incident_id)
    with pytest.raises(ConflictError) as excinfo:
        _open(db, actor, incident_id)
    assert excinfo.value.code == "investigation_already_live"


def test_open_refusals(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    with pytest.raises(ValidationError):
        open_investigation(
            db,
            actor=actor,
            incident_id=incident_id,
            title="Bad dates",
            lead_investigator="lee",
            opened_on=date(2026, 12, 21),
            due_on=date(2026, 12, 20),
        )
    with pytest.raises(ValidationError) as excinfo:
        open_investigation(
            db,
            actor=actor,
            incident_id=incident_id,
            title="Too early",
            lead_investigator="lee",
            opened_on=date(2026, 12, 19),
            due_on=date(2027, 1, 4),
        )
    assert excinfo.value.code == "investigation_opened_before_incident"
    with pytest.raises(NotFoundError):
        _open(db, actor, 9999)
    set_incident_status(
        db,
        actor=actor,
        incident_id=incident_id,
        status="closed",
        root_cause="Boards unsecured",
        closed_on=date(2026, 12, 22),
    )
    with pytest.raises(StateError) as closed:
        _open(db, actor, incident_id)
    assert closed.value.code == "incident_closed"


def test_evidence_log_append_only_while_open(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    evidence = add_evidence(
        db,
        actor=actor,
        investigation_id=investigation_id,
        kind="photo",
        description="Lift 3 toe boards missing",
        collected_by="lee",
        collected_on=date(2026, 12, 21),
        reference_path="evidence/lift3.jpg",
    )
    assert evidence["kind"] == "photo"
    with pytest.raises(ValidationError) as early:
        add_evidence(
            db,
            actor=actor,
            investigation_id=investigation_id,
            kind="statement",
            description="Witness account",
            collected_by="lee",
            collected_on=date(2026, 12, 19),
        )
    assert early.value.code == "evidence_before_incident"
    with pytest.raises(ValidationError):
        add_evidence(
            db,
            actor=actor,
            investigation_id=investigation_id,
            kind="rumour",
            description="Heard something",
            collected_by="lee",
            collected_on=date(2026, 12, 21),
        )
    investigation = get_investigation(db, investigation_id)
    assert investigation["evidence_count"] == 1
    assert len(investigation["evidence"]) == 1


def test_list_filters_and_overdue(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    _open(db, actor, incident_id)
    rows = list_investigations(db, status="open", as_of=date(2027, 1, 10))
    assert len(rows) == 1
    assert rows[0]["overdue"] is True
    assert rows[0]["days_overdue"] == 6
    assert list_investigations(db, lead_investigator="nobody") == []
    assert len(list_investigations(db, incident_id=incident_id)) == 1
    with pytest.raises(ValidationError):
        list_investigations(db, status="pending")
