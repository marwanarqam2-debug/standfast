"""Subcontractors: register, expiry states, workable gate."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.subcontractors import (
    create_subcontractor,
    get_subcontractor,
    list_subcontractors,
    require_workable,
    suspend_subcontractor,
    update_subcontractor,
)


def _sub(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "name": "Acme Scaffolds",
        "trade": "erect",
        "day_rate_cents": 25_000,
        "insurance_expires_on": date(2026, 12, 31),
        "certification": "CISRS",
        "certification_expires_on": date(2027, 6, 30),
    }
    kwargs.update(overrides)
    return create_subcontractor(db, **kwargs)


def test_create_and_expiry_states(db: Database, actor: str) -> None:
    sub = _sub(db, actor)
    assert sub["reference"] == "SUB-000001"
    current = get_subcontractor(db, sub["id"], as_of=date(2026, 6, 1))
    assert current["insurance_state"] == "current"
    later = get_subcontractor(db, sub["id"], as_of=date(2027, 7, 1))
    assert later["insurance_state"] == "expired"
    assert later["certification_state"] == "expired"
    with pytest.raises(ConflictError):
        _sub(db, actor)
    with pytest.raises(ValidationError):
        _sub(db, actor, name="Other", certification=None)


def test_workable_gate(db: Database, actor: str) -> None:
    sub = _sub(db, actor)
    require_workable(sub, on_date=date(2026, 12, 31))
    with pytest.raises(StateError):
        require_workable(sub, on_date=date(2027, 1, 1))
    unrecorded = _sub(db, actor, name="No Cover Ltd", insurance_expires_on=None)
    assert unrecorded["insurance_state"] == "unrecorded"
    with pytest.raises(StateError):
        require_workable(unrecorded, on_date=date(2026, 6, 1))


def test_update_and_suspend(db: Database, actor: str) -> None:
    sub = _sub(db, actor)
    updated = update_subcontractor(
        db,
        actor=actor,
        subcontractor_id=sub["id"],
        day_rate_cents=27_500,
        insurance_expires_on=date(2027, 12, 31),
    )
    assert updated["day_rate_cents"] == 27_500
    assert updated["insurance_expires_on"] == "2027-12-31"
    with pytest.raises(ValidationError):
        update_subcontractor(db, actor=actor, subcontractor_id=sub["id"])
    suspended = suspend_subcontractor(
        db, actor=actor, subcontractor_id=sub["id"], reason="poor quality"
    )
    assert suspended["status"] == "suspended"
    assert list_subcontractors(db, status="active") == []
    with pytest.raises(StateError):
        require_workable(suspended, on_date=date(2026, 6, 1))
