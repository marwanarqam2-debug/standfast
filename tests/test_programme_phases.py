"""Programme phases: planning, actuals, coherence of links."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import StateError, ValidationError
from standfast.hires import create_hire
from standfast.programme_phases import (
    add_phase,
    cancel_phase,
    complete_phase,
    link_phase_hire,
    reschedule_phase,
    start_phase,
)
from standfast.programmes import activate_programme, complete_programme, create_programme
from standfast.store import Database

START = date(2027, 1, 4)


def _setup(db: Database, actor: str) -> tuple[int, int]:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    programme = create_programme(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Rollout",
        starts_on=START,
        target_end_on=date(2027, 3, 31),
    )
    return customer_id, int(programme["id"])


def test_phase_planned_end_derives_from_duration(db: Database, actor: str) -> None:
    _customer_id, programme_id = _setup(db, actor)
    phase = add_phase(
        db,
        actor=actor,
        programme_id=programme_id,
        name="Erect bay 1",
        planned_start_on=START,
        duration_days=5,
    )
    assert phase["planned_end_on"] == "2027-01-08"
    moved = reschedule_phase(
        db, actor=actor, phase_id=int(phase["id"]), planned_start_on=date(2027, 1, 11)
    )
    assert moved["planned_end_on"] == "2027-01-15"
    with pytest.raises(ValidationError):
        add_phase(
            db,
            actor=actor,
            programme_id=programme_id,
            name="Zero",
            planned_start_on=START,
            duration_days=0,
        )


def test_phase_site_must_belong_to_customer(db: Database, actor: str) -> None:
    _customer_id, programme_id = _setup(db, actor)
    other_id = int(create_customer(db, actor=actor, name="Other")["id"])
    other_site = create_site(db, actor=actor, customer_id=other_id, name="Elsewhere")
    with pytest.raises(ValidationError) as exc:
        add_phase(
            db,
            actor=actor,
            programme_id=programme_id,
            name="Wrong site",
            planned_start_on=START,
            duration_days=2,
            site_id=int(other_site["id"]),
        )
    assert exc.value.code == "programme_phase_site_mismatch"


def test_full_lifecycle_to_completion(db: Database, actor: str) -> None:
    customer_id, programme_id = _setup(db, actor)
    phase = add_phase(
        db,
        actor=actor,
        programme_id=programme_id,
        name="Erect",
        planned_start_on=START,
        duration_days=5,
    )
    activate_programme(db, actor=actor, programme_id=programme_id)
    with pytest.raises(StateError) as exc:
        complete_programme(
            db, actor=actor, programme_id=programme_id, completed_on=date(2027, 1, 8)
        )
    assert exc.value.code == "programme_phases_open"
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=START,
        expected_end_date=date(2027, 2, 1),
    )
    linked = link_phase_hire(db, actor=actor, phase_id=int(phase["id"]), hire_id=int(hire["id"]))
    assert linked["hire_reference"] == hire["reference"]
    start_phase(db, actor=actor, phase_id=int(phase["id"]), actual_start_on=date(2027, 1, 6))
    with pytest.raises(ValidationError):
        complete_phase(db, actor=actor, phase_id=int(phase["id"]), actual_end_on=date(2027, 1, 5))
    done = complete_phase(
        db, actor=actor, phase_id=int(phase["id"]), actual_end_on=date(2027, 1, 12)
    )
    assert done["status"] == "completed"
    programme = complete_programme(
        db, actor=actor, programme_id=programme_id, completed_on=date(2027, 1, 12)
    )
    assert programme["status"] == "completed"


def test_link_hire_customer_mismatch_and_cancel(db: Database, actor: str) -> None:
    _customer_id, programme_id = _setup(db, actor)
    phase = add_phase(
        db,
        actor=actor,
        programme_id=programme_id,
        name="Erect",
        planned_start_on=START,
        duration_days=5,
    )
    other_id = int(create_customer(db, actor=actor, name="Other")["id"])
    hire = create_hire(
        db,
        actor=actor,
        customer_id=other_id,
        start_date=START,
        expected_end_date=date(2027, 2, 1),
    )
    with pytest.raises(ValidationError) as exc:
        link_phase_hire(db, actor=actor, phase_id=int(phase["id"]), hire_id=int(hire["id"]))
    assert exc.value.code == "programme_phase_hire_mismatch"
    cancelled = cancel_phase(db, actor=actor, phase_id=int(phase["id"]), reason="scope removed")
    assert cancelled["status"] == "cancelled"
