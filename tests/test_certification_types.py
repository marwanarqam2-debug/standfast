"""Certification types: seeded catalogue, custom types, deactivation."""

from __future__ import annotations

import pytest

from standfast.certification_types import (
    create_certification_type,
    list_certification_types,
    set_certification_type_status,
)
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database


def test_seeded_types_are_listed_with_validity(db: Database) -> None:
    rows = list_certification_types(db)
    by_code = {row["code"]: row for row in rows}
    assert by_code["SCAFFOLDER"]["validity_months"] == 60
    assert by_code["WORKING_AT_HEIGHT"]["validity_months"] == 36
    assert by_code["DRIVING_LICENCE"]["validity_months"] == 120
    assert all(row["cards_held"] == 0 for row in rows)
    assert all(row["status"] == "active" for row in rows)


def test_create_custom_type_normalises_code(db: Database, actor: str) -> None:
    row = create_certification_type(
        db,
        actor=actor,
        code="confined-space",
        name="Confined space entry",
        validity_months=24,
        category="safety",
    )
    assert row["code"] == "CONFINED-SPACE"
    assert row["validity_months"] == 24


def test_create_type_without_validity_never_expires(db: Database, actor: str) -> None:
    row = create_certification_type(db, actor=actor, code="LIFETIME", name="Lifetime award")
    assert row["validity_months"] is None


def test_duplicate_code_refused(db: Database, actor: str) -> None:
    with pytest.raises(ConflictError) as excinfo:
        create_certification_type(db, actor=actor, code="scaffolder", name="Again")
    assert excinfo.value.code == "certification_type_exists"


def test_non_positive_validity_refused(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        create_certification_type(db, actor=actor, code="X1", name="Bad", validity_months=0)


def test_deactivate_and_reactivate_type(db: Database, actor: str) -> None:
    row = set_certification_type_status(db, actor=actor, code="manual_handling", status="inactive")
    assert row["status"] == "inactive"
    assert [r["code"] for r in list_certification_types(db, status="inactive")] == [
        "MANUAL_HANDLING"
    ]
    row = set_certification_type_status(db, actor=actor, code="MANUAL_HANDLING", status="active")
    assert row["status"] == "active"


def test_unknown_type_and_bad_status_refused(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError) as excinfo:
        set_certification_type_status(db, actor=actor, code="NOPE", status="inactive")
    assert excinfo.value.code == "certification_type_not_found"
    with pytest.raises(ValidationError):
        list_certification_types(db, status="retired")
