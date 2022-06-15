"""Crew eligibility: gaps named by member, card and reason."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.certification_types import (
    add_certification_requirement,
    install_standard_requirements,
)
from standfast.certifications import grant_certification, revoke_certification
from standfast.eligibility import crew_eligibility
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database
from standfast.workforce import create_crew


def _crew(db: Database, actor: str) -> tuple[int, dict[str, int]]:
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[
            ("Jo Mercer", "supervisor"),
            ("Pat Doyle", "scaffolder"),
            ("Lee Hand", "labourer"),
            ("Dee Driver", "driver"),
        ],
    )
    return int(crew["id"]), {m["name"]: int(m["id"]) for m in crew["members"]}


def _grant_all(db: Database, actor: str, member_id: int, codes: list[str]) -> None:
    for code in codes:
        grant_certification(
            db, actor=actor, member_id=member_id, code=code, issued_on=date(2026, 1, 1)
        )


def test_no_requirements_means_eligible(db: Database, actor: str) -> None:
    crew_id, _ = _crew(db, actor)
    result = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 1))
    assert result["eligible"] is True
    assert result["requirements_configured"] is False
    assert result["gaps"] == []


def test_missing_cards_are_named_gaps(db: Database, actor: str) -> None:
    crew_id, members = _crew(db, actor)
    install_standard_requirements(db, actor=actor)
    _grant_all(db, actor, members["Jo Mercer"], ["SCAFFOLDER", "WORKING_AT_HEIGHT"])
    result = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 1))
    assert result["eligible"] is False
    gaps = {(g["member_name"], g["type_code"], g["reason"]) for g in result["gaps"]}
    assert gaps == {
        ("Pat Doyle", "SCAFFOLDER", "missing"),
        ("Pat Doyle", "WORKING_AT_HEIGHT", "missing"),
    }
    # The labourer and driver carry no erect requirement.
    by_name = {m["member_name"]: m for m in result["members"]}
    assert by_name["Lee Hand"]["eligible"] is True
    assert by_name["Jo Mercer"]["eligible"] is True


def test_expired_and_not_yet_valid_and_revoked_reasons(db: Database, actor: str) -> None:
    crew_id, members = _crew(db, actor)
    install_standard_requirements(db, actor=actor)
    grant_certification(
        db,
        actor=actor,
        member_id=members["Jo Mercer"],
        code="SCAFFOLDER",
        issued_on=date(2020, 1, 1),
    )
    grant_certification(
        db,
        actor=actor,
        member_id=members["Jo Mercer"],
        code="WORKING_AT_HEIGHT",
        issued_on=date(2026, 3, 1),
    )
    card = grant_certification(
        db,
        actor=actor,
        member_id=members["Pat Doyle"],
        code="SCAFFOLDER",
        issued_on=date(2026, 1, 1),
    )
    revoke_certification(
        db,
        actor=actor,
        certification_id=int(card["id"]),
        revoked_on=date(2026, 1, 20),
        reason="withdrawn",
    )
    _grant_all(db, actor, members["Pat Doyle"], ["WORKING_AT_HEIGHT"])
    result = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 1))
    reasons = {(g["member_name"], g["type_code"]): g for g in result["gaps"]}
    assert reasons[("Jo Mercer", "SCAFFOLDER")]["reason"] == "expired"
    assert reasons[("Jo Mercer", "SCAFFOLDER")]["expires_on"] == "2024-12-31"
    assert reasons[("Jo Mercer", "WORKING_AT_HEIGHT")]["reason"] == "not_yet_valid"
    assert reasons[("Pat Doyle", "SCAFFOLDER")]["reason"] == "revoked"
    # Before the revocation date the card still covered Pat.
    earlier = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 1, 10))
    pat_gaps = [g for g in earlier["gaps"] if g["member_name"] == "Pat Doyle"]
    assert pat_gaps == []


def test_inspect_and_driver_requirements(db: Database, actor: str) -> None:
    crew_id, members = _crew(db, actor)
    install_standard_requirements(db, actor=actor)
    inspect = crew_eligibility(db, crew_id=crew_id, job_kind="inspect", on_date=date(2026, 2, 1))
    assert {(g["member_name"], g["type_code"]) for g in inspect["gaps"]} == {
        ("Jo Mercer", "SCAFFOLD_INSPECTOR")
    }
    deliver = crew_eligibility(db, crew_id=crew_id, job_kind="deliver", on_date=date(2026, 2, 1))
    assert {(g["member_name"], g["type_code"]) for g in deliver["gaps"]} == {
        ("Dee Driver", "DRIVING_LICENCE")
    }
    _grant_all(db, actor, members["Dee Driver"], ["DRIVING_LICENCE"])
    deliver = crew_eligibility(db, crew_id=crew_id, job_kind="deliver", on_date=date(2026, 2, 1))
    assert deliver["eligible"] is True


def test_card_expiring_on_job_date_still_covers(db: Database, actor: str) -> None:
    crew_id, members = _crew(db, actor)
    add_certification_requirement(
        db, actor=actor, code="FIRST_AID", job_kind="erect", role="supervisor"
    )
    grant_certification(
        db,
        actor=actor,
        member_id=members["Jo Mercer"],
        code="FIRST_AID",
        issued_on=date(2023, 2, 2),
    )  # expires 2026-02-01
    on_day = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 1))
    assert on_day["eligible"] is True
    day_after = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 2))
    assert day_after["eligible"] is False


def test_eligibility_refusals(db: Database, actor: str) -> None:
    crew_id, _ = _crew(db, actor)
    with pytest.raises(ValidationError):
        crew_eligibility(db, crew_id=crew_id, job_kind="fly", on_date=date(2026, 2, 1))
    with pytest.raises(NotFoundError):
        crew_eligibility(db, crew_id=999, job_kind="erect", on_date=date(2026, 2, 1))
