"""RAMS: hazard scoring, bands, draft editing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, ValidationError
from standfast.risk_assessments import (
    Hazard,
    add_hazard,
    create_risk_assessment,
    get_risk_assessment,
    list_risk_assessments,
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
