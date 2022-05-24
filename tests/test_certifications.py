"""Crew certification cards: expiry arithmetic and granting."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.certification_types import set_certification_type_status
from standfast.certifications import add_months, derived_status, expiry_for, grant_certification
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database
from standfast.workforce import create_crew


def _member(db: Database, actor: str) -> int:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Jo Mercer", "supervisor")])
    return int(crew["members"][0]["id"])


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2026, 1, 15), 12, date(2027, 1, 15)),
        (date(2026, 1, 31), 1, date(2026, 2, 28)),  # clamp to month length
        (date(2024, 1, 31), 1, date(2024, 2, 29)),  # leap year clamp
        (date(2024, 2, 29), 12, date(2025, 2, 28)),  # leap day anniversary clamps
        (date(2026, 3, 31), 1, date(2026, 4, 30)),
        (date(2026, 12, 15), 2, date(2027, 2, 15)),  # across the year
        (date(2026, 1, 31), 13, date(2027, 2, 28)),
    ],
)
def test_add_months_clamps_to_month_length(start: date, months: int, expected: date) -> None:
    assert add_months(start, months) == expected


@pytest.mark.parametrize(
    ("issued", "months", "expected"),
    [
        # Valid through the day before the anniversary.
        (date(2026, 1, 15), 12, date(2027, 1, 14)),
        (date(2026, 1, 1), 1, date(2026, 1, 31)),
        # Month-end issue: clamp first, then step back a day.
        (date(2026, 1, 31), 1, date(2026, 2, 27)),
        (date(2024, 2, 29), 12, date(2025, 2, 27)),
        (date(2026, 1, 15), 60, date(2031, 1, 14)),
    ],
)
def test_expiry_is_day_before_anniversary(issued: date, months: int, expected: date) -> None:
    assert expiry_for(issued, months) == expected


def test_expiry_none_when_type_never_expires() -> None:
    assert expiry_for(date(2026, 1, 15), None) is None


def test_grant_computes_expiry_from_type_validity(db: Database, actor: str) -> None:
    member_id = _member(db, actor)
    row = grant_certification(
        db,
        actor=actor,
        member_id=member_id,
        code="working_at_height",
        issued_on=date(2026, 1, 15),
        issuer="HeightSafe",
        reference="WAH-123",
    )
    assert row["type_code"] == "WORKING_AT_HEIGHT"
    assert row["expires_on"] == "2029-01-14"  # 36 months, day before anniversary
    assert row["member_name"] == "Jo Mercer"
    assert row["crew_name"] == "Alpha"


def test_grant_explicit_expiry_wins(db: Database, actor: str) -> None:
    member_id = _member(db, actor)
    row = grant_certification(
        db,
        actor=actor,
        member_id=member_id,
        code="DRIVING_LICENCE",
        issued_on=date(2026, 1, 15),
        expires_on=date(2030, 6, 30),
        category="C+E",
    )
    assert row["expires_on"] == "2030-06-30"
    assert row["category"] == "C+E"


def test_grant_refusals(db: Database, actor: str) -> None:
    member_id = _member(db, actor)
    with pytest.raises(ValidationError) as excinfo:
        grant_certification(
            db,
            actor=actor,
            member_id=member_id,
            code="SCAFFOLDER",
            issued_on=date(2026, 2, 1),
            expires_on=date(2026, 1, 1),
        )
    assert excinfo.value.code == "certification_expiry_before_issue"
    with pytest.raises(NotFoundError):
        grant_certification(
            db, actor=actor, member_id=999, code="SCAFFOLDER", issued_on=date(2026, 1, 1)
        )
    with pytest.raises(NotFoundError):
        grant_certification(
            db, actor=actor, member_id=member_id, code="NOPE", issued_on=date(2026, 1, 1)
        )
    grant_certification(
        db,
        actor=actor,
        member_id=member_id,
        code="SCAFFOLDER",
        issued_on=date(2026, 1, 1),
        reference="SC-1",
    )
    with pytest.raises(ConflictError) as excinfo:
        grant_certification(
            db,
            actor=actor,
            member_id=member_id,
            code="SCAFFOLDER",
            issued_on=date(2026, 6, 1),
            reference="SC-1",
        )
    assert excinfo.value.code == "certification_reference_exists"
    set_certification_type_status(db, actor=actor, code="FIRST_AID", status="inactive")
    with pytest.raises(StateError) as excinfo:
        grant_certification(
            db, actor=actor, member_id=member_id, code="FIRST_AID", issued_on=date(2026, 1, 1)
        )
    assert excinfo.value.code == "certification_type_inactive"


def test_derived_status_boundaries() -> None:
    row = {"issued_on": "2026-01-15", "expires_on": "2027-01-14", "revoked_on": None}
    assert derived_status(row, as_of=date(2026, 1, 14)) == "not_yet_valid"
    assert derived_status(row, as_of=date(2026, 1, 15)) == "valid"
    assert derived_status(row, as_of=date(2026, 12, 14)) == "valid"
    assert derived_status(row, as_of=date(2026, 12, 15)) == "expiring"  # 30 days out
    assert derived_status(row, as_of=date(2027, 1, 14)) == "expiring"  # last valid day
    assert derived_status(row, as_of=date(2027, 1, 15)) == "expired"
    never = {"issued_on": "2026-01-15", "expires_on": None, "revoked_on": None}
    assert derived_status(never, as_of=date(2099, 1, 1)) == "valid"
    revoked = {**row, "revoked_on": "2026-06-01"}
    assert derived_status(revoked, as_of=date(2026, 6, 2)) == "revoked"
