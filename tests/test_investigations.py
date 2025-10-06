"""Incident investigations: opening, evidence log, lifecycle."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.incidents import get_incident, record_incident, set_incident_status
from standfast.investigation_actions import (
    add_recommendation,
    convert_recommendation,
    list_recommendations,
    reject_recommendation,
)
from standfast.investigations import (
    add_evidence,
    cancel_investigation,
    conclude_investigation,
    get_investigation,
    list_investigations,
    open_investigation,
    sign_off_investigation,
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


def _evidence(db: Database, actor: str, investigation_id: int) -> None:
    add_evidence(
        db,
        actor=actor,
        investigation_id=investigation_id,
        kind="statement",
        description="Scaffolder statement",
        collected_by="lee",
        collected_on=date(2026, 12, 21),
    )


def test_conclude_requires_evidence_and_category(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    with pytest.raises(StateError) as excinfo:
        conclude_investigation(
            db,
            actor="lee",
            investigation_id=investigation_id,
            root_cause_category="procedure",
            root_cause_detail="Toe boards not fitted",
            findings_summary="Lift 3 lacked toe boards",
            concluded_on=date(2026, 12, 28),
        )
    assert excinfo.value.code == "investigation_no_evidence"
    _evidence(db, actor, investigation_id)
    with pytest.raises(ValidationError):
        conclude_investigation(
            db,
            actor="lee",
            investigation_id=investigation_id,
            root_cause_category="bad_luck",
            root_cause_detail="Toe boards not fitted",
            findings_summary="Lift 3 lacked toe boards",
            concluded_on=date(2026, 12, 28),
        )
    concluded = conclude_investigation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        root_cause_category="procedure",
        root_cause_detail="Toe boards not fitted",
        findings_summary="Lift 3 lacked toe boards",
        concluded_on=date(2026, 12, 28),
    )
    assert concluded["status"] == "concluded"
    # evidence log is closed once concluded
    with pytest.raises(StateError):
        _evidence(db, actor, investigation_id)


def test_signoff_segregated_and_writes_root_cause(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    _evidence(db, actor, investigation_id)
    conclude_investigation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        root_cause_category="procedure",
        root_cause_detail="Toe boards not fitted",
        findings_summary="Lift 3 lacked toe boards",
        concluded_on=date(2026, 12, 28),
    )
    with pytest.raises(ConflictError) as excinfo:
        sign_off_investigation(
            db, actor="lee", investigation_id=investigation_id, signed_off_on=date(2026, 12, 29)
        )
    assert excinfo.value.code == "investigation_signoff_segregation"
    signed = sign_off_investigation(
        db, actor="pat", investigation_id=investigation_id, signed_off_on=date(2026, 12, 29)
    )
    assert signed["status"] == "signed_off"
    incident = get_incident(db, incident_id)
    assert incident["root_cause"] == "procedure: Toe boards not fitted"
    # incident can now close through its normal gate
    closed = set_incident_status(
        db,
        actor=actor,
        incident_id=incident_id,
        status="closed",
        root_cause=str(incident["root_cause"]),
        closed_on=date(2026, 12, 30),
    )
    assert closed["status"] == "closed"


def test_cancel_frees_incident_for_new_investigation(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    cancelled = cancel_investigation(
        db,
        actor=actor,
        investigation_id=investigation_id,
        reason="Lead investigator reassigned",
        cancelled_on=date(2026, 12, 22),
    )
    assert cancelled["status"] == "cancelled"
    replacement = _open(db, actor, incident_id)
    assert replacement != investigation_id
    with pytest.raises(StateError):
        cancel_investigation(
            db,
            actor=actor,
            investigation_id=investigation_id,
            reason="Again",
            cancelled_on=date(2026, 12, 23),
        )


def test_recommendations_become_corrective_actions(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    recommendation = add_recommendation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        description="Fit toe boards on every lift before access",
        owner="pat",
        due_on=date(2027, 1, 10),
        priority="high",
    )
    assert recommendation["status"] == "open"
    converted = convert_recommendation(
        db, actor="lee", recommendation_id=int(recommendation["id"]), actioned_on=date(2026, 12, 28)
    )
    assert converted["status"] == "actioned"
    assert converted["corrective_action_status"] == "open"
    incident = get_incident(db, incident_id)
    assert len(incident["actions"]) == 1
    assert incident["actions"][0]["owner"] == "pat"
    with pytest.raises(StateError):
        convert_recommendation(
            db,
            actor="lee",
            recommendation_id=int(recommendation["id"]),
            actioned_on=date(2026, 12, 29),
        )


def test_signoff_blocked_by_undecided_recommendation(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    _evidence(db, actor, investigation_id)
    recommendation = add_recommendation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        description="Toolbox talk on toe boards",
        owner="pat",
        due_on=date(2027, 1, 10),
    )
    conclude_investigation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        root_cause_category="training",
        root_cause_detail="Crew not briefed",
        findings_summary="No toolbox talk record",
        concluded_on=date(2026, 12, 28),
    )
    with pytest.raises(StateError) as excinfo:
        sign_off_investigation(
            db, actor="pat", investigation_id=investigation_id, signed_off_on=date(2026, 12, 29)
        )
    assert excinfo.value.code == "investigation_open_recommendations"
    rejected = reject_recommendation(
        db,
        actor="pat",
        recommendation_id=int(recommendation["id"]),
        reason="Covered by existing weekly talk",
        rejected_on=date(2026, 12, 29),
    )
    assert rejected["status"] == "rejected"
    signed = sign_off_investigation(
        db, actor="pat", investigation_id=investigation_id, signed_off_on=date(2026, 12, 30)
    )
    assert signed["status"] == "signed_off"
    assert list_recommendations(db, status="rejected")[0]["reject_reason"]


def test_recommendation_refusals(db: Database, actor: str) -> None:
    incident_id = _incident(db, actor)
    investigation_id = _open(db, actor, incident_id)
    with pytest.raises(ValidationError):
        add_recommendation(
            db,
            actor="lee",
            investigation_id=investigation_id,
            description="Too early",
            owner="pat",
            due_on=date(2026, 12, 19),
        )
    with pytest.raises(ValidationError):
        add_recommendation(
            db,
            actor="lee",
            investigation_id=investigation_id,
            description="Bad priority",
            owner="pat",
            due_on=date(2027, 1, 10),
            priority="urgent",
        )
    rows = list_recommendations(db, as_of=date(2027, 2, 1))
    assert rows == []
