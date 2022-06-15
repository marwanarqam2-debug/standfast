"""Safety edge cases: context mismatches and date-order refusals."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, ValidationError
from standfast.incidents import (
    cancel_corrective_action,
    complete_corrective_action,
    list_corrective_actions,
    record_incident,
    set_incident_status,
)
from standfast.jobs import schedule_job
from standfast.permits import create_permit, get_permit
from standfast.risk_assessments import (
    Hazard,
    approve_risk_assessment,
    create_risk_assessment,
    record_rams_review,
)
from standfast.store import Database

FALL = Hazard(
    hazard="Fall from height",
    likelihood=3,
    severity=5,
    controls="Harness",
    residual_likelihood=1,
    residual_severity=5,
)


def _site(db: Database, actor: str) -> tuple[int, int]:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    return int(customer["id"]), int(site["id"])


def test_permit_context_not_found_and_mismatch(db: Database, actor: str) -> None:
    customer_id, site_id = _site(db, actor)
    other = create_site(db, actor=actor, customer_id=customer_id, name="Other")
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=customer_id,
        site_id=site_id,
    )
    with pytest.raises(NotFoundError):
        create_permit(db, actor=actor, kind="hot_work", issued_on=date(2026, 1, 20), job_id=999)
    with pytest.raises(NotFoundError):
        create_permit(db, actor=actor, kind="hot_work", issued_on=date(2026, 1, 20), site_id=999)
    with pytest.raises(ValidationError) as excinfo:
        create_permit(
            db,
            actor=actor,
            kind="hot_work",
            issued_on=date(2026, 1, 20),
            job_id=int(job["id"]),
            site_id=int(other["id"]),
        )
    assert excinfo.value.code == "safety_context_mismatch"
    with pytest.raises(NotFoundError):
        get_permit(db, 999)


def test_incident_close_before_occurred_refused(db: Database, actor: str) -> None:
    _, site_id = _site(db, actor)
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 2),
        severity="minor",
        description="Cut hand",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 2),
        site_id=site_id,
    )
    with pytest.raises(ValidationError) as excinfo:
        set_incident_status(
            db,
            actor=actor,
            incident_id=int(incident["id"]),
            status="closed",
            root_cause="Worn gloves",
            closed_on=date(2026, 2, 1),
        )
    assert excinfo.value.code == "incident_closed_before_occurred"


def test_corrective_action_not_found_and_bad_status(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        complete_corrective_action(db, actor=actor, action_id=999)
    with pytest.raises(NotFoundError):
        cancel_corrective_action(db, actor=actor, action_id=999, reason="nope")
    with pytest.raises(ValidationError):
        list_corrective_actions(db, status="shiny")
    with pytest.raises(NotFoundError):
        list_corrective_actions(db, incident_id=999)


def test_rams_date_order_refusals(db: Database, actor: str) -> None:
    _, site_id = _site(db, actor)
    row = create_risk_assessment(
        db,
        actor=actor,
        title="Erect",
        assessor="Jo Mercer",
        assessed_on=date(2026, 1, 20),
        site_id=site_id,
        hazards=(FALL,),
    )
    with pytest.raises(ValidationError) as excinfo:
        approve_risk_assessment(
            db,
            actor="Pat Doyle",
            assessment_id=int(row["id"]),
            approved_on=date(2026, 1, 19),
        )
    assert excinfo.value.code == "rams_approval_before_assessment"
    approve_risk_assessment(
        db,
        actor="Pat Doyle",
        assessment_id=int(row["id"]),
        approved_on=date(2026, 1, 21),
    )
    with pytest.raises(ValidationError):
        record_rams_review(
            db,
            actor=actor,
            assessment_id=int(row["id"]),
            reviewed_on=date(2026, 2, 1),
            review_due_on=date(2026, 1, 15),
        )
