"""Training records: evidence, expiry, and no automatic card."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.certification_types import install_standard_requirements
from standfast.eligibility import crew_eligibility
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database
from standfast.training import expiring_training, list_training, record_training
from standfast.workforce import create_crew


def _member(db: Database, actor: str) -> tuple[int, int]:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Jo Mercer", "supervisor")])
    return int(crew["id"]), int(crew["members"][0]["id"])


def test_record_and_list_training(db: Database, actor: str) -> None:
    _, member_id = _member(db, actor)
    row = record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Working at height refresher",
        completed_on=date(2026, 1, 10),
        provider="HeightSafe",
        expires_on=date(2029, 1, 9),
        result="pass",
        code="working_at_height",
        reference="TR-9",
    )
    assert row["type_code"] == "WORKING_AT_HEIGHT"
    assert row["member_name"] == "Jo Mercer"
    record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Manual handling",
        completed_on=date(2026, 1, 12),
        result="fail",
    )
    rows = list_training(db, member_id=member_id)
    assert [r["title"] for r in rows] == ["Manual handling", "Working at height refresher"]
    assert [r["title"] for r in list_training(db, result="pass")] == ["Working at height refresher"]


def test_training_alone_does_not_grant_eligibility(db: Database, actor: str) -> None:
    crew_id, member_id = _member(db, actor)
    install_standard_requirements(db, actor=actor)
    record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Scaffolder course",
        completed_on=date(2026, 1, 10),
        result="pass",
        code="SCAFFOLDER",
    )
    result = crew_eligibility(db, crew_id=crew_id, job_kind="erect", on_date=date(2026, 2, 1))
    assert result["eligible"] is False
    assert {g["type_code"] for g in result["gaps"]} == {"SCAFFOLDER", "WORKING_AT_HEIGHT"}


def test_training_refusals(db: Database, actor: str) -> None:
    _, member_id = _member(db, actor)
    with pytest.raises(ValidationError):
        record_training(
            db,
            actor=actor,
            member_id=member_id,
            title="Course",
            completed_on=date(2026, 2, 1),
            expires_on=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        record_training(
            db,
            actor=actor,
            member_id=member_id,
            title="Course",
            completed_on=date(2026, 2, 1),
            result="distinction",
        )
    with pytest.raises(NotFoundError):
        record_training(
            db, actor=actor, member_id=999, title="Course", completed_on=date(2026, 2, 1)
        )
    with pytest.raises(NotFoundError):
        record_training(
            db,
            actor=actor,
            member_id=member_id,
            title="Course",
            completed_on=date(2026, 2, 1),
            code="NOPE",
        )


def test_expiring_training_report(db: Database, actor: str) -> None:
    _, member_id = _member(db, actor)
    record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Old course",
        completed_on=date(2023, 1, 1),
        expires_on=date(2026, 1, 1),
    )
    record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Soon course",
        completed_on=date(2023, 3, 1),
        expires_on=date(2026, 3, 1),
    )
    record_training(
        db,
        actor=actor,
        member_id=member_id,
        title="Fresh course",
        completed_on=date(2026, 1, 1),
        expires_on=date(2029, 1, 1),
    )
    record_training(
        db, actor=actor, member_id=member_id, title="No expiry", completed_on=date(2026, 1, 1)
    )
    rows = expiring_training(db, as_of=date(2026, 2, 1), within_days=90)
    assert [(r["title"], r["status"], r["days_remaining"]) for r in rows] == [
        ("Old course", "expired", -31),
        ("Soon course", "expiring", 28),
    ]
    with pytest.raises(ValidationError):
        expiring_training(db, within_days=-1)
