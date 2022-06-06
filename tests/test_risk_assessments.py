"""RAMS: hazard scoring, bands, draft editing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.risk_assessments import (
    Hazard,
    add_hazard,
    approve_risk_assessment,
    create_risk_assessment,
    get_risk_assessment,
    list_risk_assessments,
    record_rams_review,
    remove_hazard,
    risk_band,
)
from standfast.store import Database

FALL = Hazard(
    hazard="Fall from height",
    likelihood=3,
    severity=5,
    controls="Harness clipped to ledger, edge protection",
    residual_likelihood=1,
    residual_severity=5,
    who_at_risk="Scaffolders",
)
DROPPED = Hazard(
    hazard="Dropped fitting",
    likelihood=3,
    severity=4,
    controls="Exclusion zone, tool lanyards",
    residual_likelihood=2,
    residual_severity=3,
)


def _site(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    return int(site["id"])


@pytest.mark.parametrize(
    ("score", "band"),
    [
        (1, "low"),
        (4, "low"),
        (5, "medium"),
        (9, "medium"),
        (10, "high"),
        (15, "high"),
        (16, "extreme"),
        (25, "extreme"),
    ],
)
def test_risk_band_matrix(score: int, band: str) -> None:
    assert risk_band(score) == band


def test_risk_band_refuses_out_of_range() -> None:
    with pytest.raises(ValidationError):
        risk_band(0)
    with pytest.raises(ValidationError):
        risk_band(26)


def test_create_assessment_with_hazards(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    row = create_risk_assessment(
        db,
        actor=actor,
        title="Erect facade scaffold",
        assessor="Jo Mercer",
        assessed_on=date(2026, 1, 20),
        site_id=site_id,
        review_due_on=date(2026, 7, 20),
        hazards=(FALL, DROPPED),
    )
    assert row["reference"] == "RAMS-000001"
    assert row["status"] == "draft"
    assert row["hazard_count"] == 2
    # Residual risk is the worst hazard's residual: max(5, 6).
    assert row["residual_risk_score"] == 6
    assert row["residual_band"] == "medium"
    fall = row["hazards"][0]
    assert fall["initial_score"] == 15
    assert fall["initial_band"] == "high"
    assert fall["residual_score"] == 5


def test_hazard_validation(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    worse = Hazard(
        hazard="Fall",
        likelihood=1,
        severity=5,
        controls="None",
        residual_likelihood=3,
        residual_severity=5,
    )
    with pytest.raises(ValidationError) as excinfo:
        create_risk_assessment(
            db,
            actor=actor,
            title="T",
            assessor="Jo",
            assessed_on=date(2026, 1, 20),
            site_id=site_id,
            hazards=(worse,),
        )
    assert excinfo.value.code == "risk_residual_exceeds_initial"
    out_of_range = Hazard(
        hazard="Fall",
        likelihood=6,
        severity=5,
        controls="Harness",
        residual_likelihood=1,
        residual_severity=5,
    )
    with pytest.raises(ValidationError) as excinfo:
        create_risk_assessment(
            db,
            actor=actor,
            title="T",
            assessor="Jo",
            assessed_on=date(2026, 1, 20),
            site_id=site_id,
            hazards=(out_of_range,),
        )
    assert excinfo.value.code == "risk_factor_invalid"
    with pytest.raises(ValidationError):
        create_risk_assessment(
            db,
            actor=actor,
            title="T",
            assessor="Jo",
            assessed_on=date(2026, 1, 20),
            site_id=site_id,
            review_due_on=date(2026, 1, 1),
        )


def test_add_and_remove_hazard_in_draft(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    row = create_risk_assessment(
        db,
        actor=actor,
        title="T",
        assessor="Jo",
        assessed_on=date(2026, 1, 20),
        site_id=site_id,
    )
    assert row["residual_risk_score"] == 0
    assert row["residual_band"] is None
    row = add_hazard(db, actor=actor, assessment_id=int(row["id"]), hazard=FALL)
    assert row["residual_risk_score"] == 5
    hazard_id = int(row["hazards"][0]["id"])
    row = remove_hazard(db, actor=actor, assessment_id=int(row["id"]), hazard_id=hazard_id)
    assert row["hazard_count"] == 0
    assert row["residual_risk_score"] == 0
    with pytest.raises(NotFoundError):
        remove_hazard(db, actor=actor, assessment_id=int(row["id"]), hazard_id=999)
    with pytest.raises(NotFoundError):
        get_risk_assessment(db, 999)


def test_list_assessments(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    create_risk_assessment(
        db,
        actor=actor,
        title="One",
        assessor="Jo",
        assessed_on=date(2026, 1, 20),
        site_id=site_id,
        hazards=(FALL,),
    )
    create_risk_assessment(
        db,
        actor=actor,
        title="Two",
        assessor="Pat",
        assessed_on=date(2026, 1, 21),
    )
    assert len(list_risk_assessments(db)) == 2
    assert [r["title"] for r in list_risk_assessments(db, site_id=site_id)] == ["One"]
    assert len(list_risk_assessments(db, status="draft")) == 2
    with pytest.raises(ValidationError):
        list_risk_assessments(db, status="shiny")


def _draft(db: Database, actor: str, site_id: int, hazards=(FALL,)) -> dict:
    return create_risk_assessment(
        db,
        actor=actor,
        title="Erect",
        assessor="Jo Mercer",
        assessed_on=date(2026, 1, 20),
        site_id=site_id,
        hazards=hazards,
    )


def test_approve_segregation_and_lifecycle(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    row = _draft(db, actor, site_id)
    with pytest.raises(StateError) as excinfo:
        approve_risk_assessment(db, actor="Jo Mercer", assessment_id=int(row["id"]))
    assert excinfo.value.code == "rams_approver_is_assessor"
    approved = approve_risk_assessment(
        db, actor="Pat Doyle", assessment_id=int(row["id"]), approved_on=date(2026, 1, 21)
    )
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "Pat Doyle"
    with pytest.raises(StateError):
        approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(row["id"]))
    # Hazards freeze once approved.
    with pytest.raises(StateError) as excinfo:
        add_hazard(db, actor=actor, assessment_id=int(row["id"]), hazard=DROPPED)
    assert excinfo.value.code == "rams_not_draft"


def test_approve_refuses_empty_and_extreme(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    empty = _draft(db, actor, site_id, hazards=())
    with pytest.raises(StateError) as excinfo:
        approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(empty["id"]))
    assert excinfo.value.code == "rams_no_hazards"
    extreme = Hazard(
        hazard="Collapse",
        likelihood=4,
        severity=5,
        controls="Design check",
        residual_likelihood=4,
        residual_severity=4,
    )
    row = _draft(db, actor, site_id, hazards=(extreme,))
    assert row["residual_risk_score"] == 16
    with pytest.raises(StateError) as excinfo:
        approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(row["id"]))
    assert excinfo.value.code == "rams_residual_extreme"


def test_supersede_on_successor_approval(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    first = _draft(db, actor, site_id)
    approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(first["id"]))
    second = create_risk_assessment(
        db,
        actor=actor,
        title="Erect v2",
        assessor="Jo Mercer",
        assessed_on=date(2026, 2, 1),
        site_id=site_id,
        hazards=(FALL, DROPPED),
        supersedes_id=int(first["id"]),
    )
    # Predecessor stays approved until the successor is approved.
    assert get_risk_assessment(db, int(first["id"]))["status"] == "approved"
    approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(second["id"]))
    old = get_risk_assessment(db, int(first["id"]))
    assert old["status"] == "superseded"
    assert old["superseded_by_id"] == second["id"]
    # A superseded assessment cannot be superseded again.
    with pytest.raises(StateError):
        create_risk_assessment(
            db,
            actor=actor,
            title="v3",
            assessor="Jo Mercer",
            assessed_on=date(2026, 3, 1),
            site_id=site_id,
            supersedes_id=int(first["id"]),
        )


def test_record_review(db: Database, actor: str) -> None:
    site_id = _site(db, actor)
    row = _draft(db, actor, site_id)
    with pytest.raises(StateError):
        record_rams_review(
            db, actor=actor, assessment_id=int(row["id"]), reviewed_on=date(2026, 2, 1)
        )
    approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(row["id"]))
    reviewed = record_rams_review(
        db,
        actor=actor,
        assessment_id=int(row["id"]),
        reviewed_on=date(2026, 2, 1),
        review_due_on=date(2026, 8, 1),
    )
    assert reviewed["reviewed_on"] == "2026-02-01"
    assert reviewed["review_due_on"] == "2026-08-01"
    with pytest.raises(ValidationError):
        record_rams_review(
            db, actor=actor, assessment_id=int(row["id"]), reviewed_on=date(2026, 1, 1)
        )


def test_rams_required_job_cannot_start_without_approved_assessment(
    db: Database, actor: str
) -> None:
    from standfast.jobs import schedule_job, start_job

    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        rams_required=True,
    )
    assert job["rams_required"] == 1
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert excinfo.value.code == "job_rams_required"
    draft = create_risk_assessment(
        db,
        actor=actor,
        title="Repair",
        assessor="Jo Mercer",
        assessed_on=date(2026, 1, 20),
        job_id=int(job["id"]),
        hazards=(FALL,),
    )
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert "RAMS-000001 is draft" in excinfo.value.message
    approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(draft["id"]))
    assert start_job(db, actor=actor, job_id=int(job["id"]))["status"] == "in_progress"


def test_rams_past_review_due_does_not_cover_start(db: Database, actor: str) -> None:
    from standfast.catalogue import create_component
    from standfast.hires import add_line, create_hire, reserve_hire
    from standfast.jobs import schedule_job, start_job

    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        start_date=date(2026, 2, 1),
        expected_end_date=date(2026, 3, 1),
    )
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=10)
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        hire_id=int(hire["id"]),
        rams_required=True,
    )
    # An approved hire-level assessment covers the job -- until review due.
    assessment = create_risk_assessment(
        db,
        actor=actor,
        title="Hire RAMS",
        assessor="Jo Mercer",
        assessed_on=date(2026, 1, 20),
        hire_id=int(hire["id"]),
        review_due_on=date(2026, 2, 1),
        hazards=(FALL,),
    )
    approve_risk_assessment(db, actor="Pat Doyle", assessment_id=int(assessment["id"]))
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert "past its review due date" in excinfo.value.message
    record_rams_review(
        db,
        actor=actor,
        assessment_id=int(assessment["id"]),
        reviewed_on=date(2026, 2, 1),
        review_due_on=date(2026, 8, 1),
    )
    assert start_job(db, actor=actor, job_id=int(job["id"]))["status"] == "in_progress"
