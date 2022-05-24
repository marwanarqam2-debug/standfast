"""Certification types: seeded catalogue, custom types, deactivation."""

from __future__ import annotations

import pytest

from standfast.certification_types import (
    add_certification_requirement,
    create_certification_type,
    install_standard_requirements,
    list_certification_requirements,
    list_certification_types,
    remove_certification_requirement,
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


def test_requirements_add_list_remove(db: Database, actor: str) -> None:
    row = add_certification_requirement(
        db, actor=actor, code="SCAFFOLDER", job_kind="erect", role="scaffolder"
    )
    assert row["type_code"] == "SCAFFOLDER"
    add_certification_requirement(db, actor=actor, code="FIRST_AID", role="supervisor")
    add_certification_requirement(db, actor=actor, code="MANUAL_HANDLING", job_kind="collect")
    # A role-only requirement applies on every kind; a kind-only one to
    # every role on that kind.
    erect = list_certification_requirements(db, job_kind="erect")
    assert {r["type_code"] for r in erect} == {"SCAFFOLDER", "FIRST_AID"}
    collect = list_certification_requirements(db, job_kind="collect", role="labourer")
    assert {r["type_code"] for r in collect} == {"MANUAL_HANDLING"}
    removed = remove_certification_requirement(db, actor=actor, requirement_id=int(row["id"]))
    assert removed["type_code"] == "SCAFFOLDER"
    assert len(list_certification_requirements(db)) == 2


def test_requirement_needs_scope_and_refuses_duplicates(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        add_certification_requirement(db, actor=actor, code="SCAFFOLDER")
    assert excinfo.value.code == "certification_requirement_scope_missing"
    add_certification_requirement(db, actor=actor, code="SCAFFOLDER", role="scaffolder")
    with pytest.raises(ConflictError) as excinfo:
        add_certification_requirement(db, actor=actor, code="scaffolder", role="scaffolder")
    assert excinfo.value.code == "certification_requirement_exists"
    with pytest.raises(ValidationError):
        add_certification_requirement(db, actor=actor, code="SCAFFOLDER", job_kind="fly")
    with pytest.raises(ValidationError):
        add_certification_requirement(db, actor=actor, code="SCAFFOLDER", role="wizard")
    with pytest.raises(NotFoundError):
        add_certification_requirement(db, actor=actor, code="NOPE", role="scaffolder")


def test_remove_unknown_requirement_refused(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError) as excinfo:
        remove_certification_requirement(db, actor=actor, requirement_id=999)
    assert excinfo.value.code == "certification_requirement_not_found"


def test_install_standard_requirements_is_idempotent(db: Database, actor: str) -> None:
    result = install_standard_requirements(db, actor=actor)
    # SCAFFOLDER 3x3 + WORKING_AT_HEIGHT 3x3 + INSPECTOR 1x2 + LICENCE 2x1.
    assert result == {"installed": 22, "skipped": 0, "total": 22}
    again = install_standard_requirements(db, actor=actor)
    assert again == {"installed": 0, "skipped": 22, "total": 22}
    erect = list_certification_requirements(db, job_kind="erect", role="scaffolder")
    assert {r["type_code"] for r in erect} == {"SCAFFOLDER", "WORKING_AT_HEIGHT"}
    inspect = list_certification_requirements(db, job_kind="inspect", role="supervisor")
    assert {r["type_code"] for r in inspect} == {"SCAFFOLD_INSPECTOR"}
    deliver = list_certification_requirements(db, job_kind="deliver", role="driver")
    assert {r["type_code"] for r in deliver} == {"DRIVING_LICENCE"}
    # Labourers carry no standard requirement.
    assert list_certification_requirements(db, job_kind="erect", role="labourer") == []


def test_install_standard_completes_partial_matrix(db: Database, actor: str) -> None:
    add_certification_requirement(
        db, actor=actor, code="SCAFFOLDER", job_kind="erect", role="scaffolder"
    )
    add_certification_requirement(db, actor=actor, code="FIRST_AID", role="supervisor")
    result = install_standard_requirements(db, actor=actor)
    assert result["installed"] == 21
    assert result["skipped"] == 1
    # The yard's own extra requirement survives.
    codes = {r["type_code"] for r in list_certification_requirements(db)}
    assert "FIRST_AID" in codes
