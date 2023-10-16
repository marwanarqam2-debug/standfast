"""Gate log: entry/exit, double-entry refusal, induction advisory."""

from __future__ import annotations

from datetime import datetime

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.gate import list_movements, on_site, record_entry, record_exit
from standfast.store import Database
from standfast.yards import create_yard


def seed_yard(db: Database) -> int:
    return int(create_yard(db, actor="sam", name="North Yard")["id"])


def test_entry_exit_and_on_site(db: Database) -> None:
    yard_id = seed_yard(db)
    movement = record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="vehicle",
        subject_name="SF-1",
        entered_at=datetime(2026, 2, 1, 8, 30),
        purpose="delivery",
        company="GreenHaul",
    )
    assert movement["induction"] == "not_checked"
    assert len(on_site(db, yard_id=yard_id)) == 1
    with pytest.raises(ConflictError):
        record_entry(
            db,
            actor="sam",
            yard_id=yard_id,
            kind="vehicle",
            subject_name="sf-1",
            entered_at=datetime(2026, 2, 1, 9, 0),
        )
    exited = record_exit(
        db,
        actor="sam",
        movement_id=int(movement["id"]),
        exited_at=datetime(2026, 2, 1, 10, 15),
    )
    assert exited["exited_at"] == "2026-02-01T10:15"
    assert on_site(db) == []
    with pytest.raises(StateError):
        record_exit(
            db,
            actor="sam",
            movement_id=int(movement["id"]),
            exited_at=datetime(2026, 2, 1, 11, 0),
        )
    assert len(list_movements(db, kind="vehicle")) == 1


def test_exit_before_entry_refused(db: Database) -> None:
    yard_id = seed_yard(db)
    movement = record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="visitor",
        subject_name="Jo Inspector",
        entered_at=datetime(2026, 2, 1, 9, 0),
        purpose="inspection",
    )
    with pytest.raises(ValidationError):
        record_exit(
            db,
            actor="sam",
            movement_id=int(movement["id"]),
            exited_at=datetime(2026, 2, 1, 8, 0),
        )


def test_induction_advisory_warns(db: Database) -> None:
    yard_id = seed_yard(db)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO sites (customer_id, name, created_at)"
            " VALUES (1, 'Tower A', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO crews (name, created_at) VALUES ('Alpha', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at)"
            " VALUES (1, 'Pat Doyle', '2026-01-01T00:00:00+00:00')"
        )
    movement = record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="visitor",
        subject_name="Jo Inspector",
        entered_at=datetime(2026, 2, 1, 9, 0),
        purpose="inspection",
        site_id=1,
        member_id=1,
    )
    assert movement["induction"] == "missing"
    assert movement["warnings"]
