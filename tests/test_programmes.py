"""Programme lifecycle: create, activate, complete, cancel."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import StateError, ValidationError
from standfast.programmes import (
    activate_programme,
    cancel_programme,
    complete_programme,
    create_programme,
    get_programme,
    list_programmes,
)
from standfast.store import Database

START = date(2027, 1, 4)
TARGET = date(2027, 3, 31)


def _customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme Builders")["id"])


def _programme(db: Database, actor: str) -> dict:
    return create_programme(
        db,
        actor=actor,
        customer_id=_customer(db, actor),
        title="North depot rollout",
        starts_on=START,
        target_end_on=TARGET,
    )


def test_create_and_list(db: Database, actor: str) -> None:
    programme = _programme(db, actor)
    assert programme["reference"] == "PRG-000001"
    assert programme["status"] == "draft"
    assert programme["customer_name"] == "Acme Builders"
    assert [row["id"] for row in list_programmes(db, status="draft")] == [programme["id"]]
    assert list_programmes(db, status="active") == []
    detail = get_programme(db, int(programme["id"]))
    assert detail["phases"] == []
    assert detail["dependencies"] == []


def test_create_refuses_bad_dates_and_missing_customer(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    with pytest.raises(ValidationError) as exc:
        create_programme(
            db,
            actor=actor,
            customer_id=customer_id,
            title="Backwards",
            starts_on=TARGET,
            target_end_on=START,
        )
    assert exc.value.code == "programme_dates_invalid"
    with pytest.raises(Exception) as missing:
        create_programme(
            db,
            actor=actor,
            customer_id=999,
            title="Ghost",
            starts_on=START,
            target_end_on=TARGET,
        )
    assert getattr(missing.value, "code", "") == "customer_not_found"


def test_activate_needs_phases(db: Database, actor: str) -> None:
    programme = _programme(db, actor)
    with pytest.raises(StateError) as exc:
        activate_programme(db, actor=actor, programme_id=int(programme["id"]))
    assert exc.value.code == "programme_no_phases"


def test_cancel_is_terminal(db: Database, actor: str) -> None:
    programme = _programme(db, actor)
    cancelled = cancel_programme(
        db, actor=actor, programme_id=int(programme["id"]), reason="customer paused"
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_reason"] == "customer paused"
    with pytest.raises(StateError):
        complete_programme(db, actor=actor, programme_id=int(programme["id"]), completed_on=TARGET)


def test_programme_document(db: Database, actor: str) -> None:
    from standfast.documents.core import render_document
    from standfast.documents.programme import programme_document
    from standfast.programme_phases import add_phase

    programme = _programme(db, actor)
    add_phase(
        db,
        actor=actor,
        programme_id=int(programme["id"]),
        name="Erect bay 1",
        planned_start_on=START,
        duration_days=5,
    )
    document = programme_document(db, int(programme["id"]))
    assert document["kind"] == "programme"
    text = render_document(document, format="text")
    assert "PRG-000001" in text
    assert "Erect bay 1" in text
    assert "Critical path" in text
