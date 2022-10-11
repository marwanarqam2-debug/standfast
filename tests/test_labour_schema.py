from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database
from standfast.workforce import create_crew


def _member_id(db: Database) -> int:
    crew = create_crew(db, actor="sam", name="Alpha", members=[("Jo", "scaffolder")])
    return int(crew["members"][0]["id"])


def test_migration_13_defaults_and_version(db: Database) -> None:
    member_id = _member_id(db)
    with db.read() as conn:
        member = conn.execute(
            "SELECT hourly_rate_cents, overtime_multiplier_bp FROM crew_members WHERE id = ?",
            (member_id,),
        ).fetchone()
        assert member["hourly_rate_cents"] == 0
        assert member["overtime_multiplier_bp"] == 15000
        version = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        assert version["v"] >= 13


def test_migration_13_week_must_start_monday(db: Database) -> None:
    member_id = _member_id(db)
    # 2026-12-22 is a Tuesday; 2026-12-21 is a Monday.
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, created_by, created_at)"
            " VALUES (?, '2026-12-22', 'sam', '2026-12-24')",
            (member_id,),
        )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, created_by, created_at)"
            " VALUES (?, '2026-12-21', 'sam', '2026-12-24')",
            (member_id,),
        )


def test_migration_13_segregation_and_coherence_checks(db: Database) -> None:
    member_id = _member_id(db)
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, status, created_by,"
            " created_at, submitted_by, approved_by)"
            " VALUES (?, '2026-12-21', 'approved', 'sam', '2026-12-24', 'sam', 'sam')",
            (member_id,),
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO leave_records (member_id, kind, starts_on, ends_on, status,"
            " requested_by, created_at)"
            " VALUES (?, 'holiday', '2026-12-28', '2026-12-27', 'pending', 'sam',"
            " '2026-12-24')",
            (member_id,),
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO availability_exceptions (member_id, exception_date,"
            " start_time, reason, created_by, created_at)"
            " VALUES (?, '2026-12-28', '09:00', 'dentist', 'sam', '2026-12-24')",
            (member_id,),
        )


def test_migration_13_transfer_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO yards (name, created_at) VALUES ('North', '2026-12-24'),"
            " ('South', '2026-12-24')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO transfer_orders (reference, from_yard_id, to_yard_id,"
            " created_by, created_at) VALUES ('TRF-1', 1, 1, 'sam', '2026-12-24')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO transfer_orders (reference, from_yard_id, to_yard_id, status,"
            " created_by, created_at)"
            " VALUES ('TRF-2', 1, 2, 'cancelled', 'sam', '2026-12-24')"
        )


def test_member_rates_set_and_validated(db: Database) -> None:
    from standfast.errors import ValidationError
    from standfast.workforce import add_crew_member, get_member, set_member_rate

    crew = create_crew(db, actor="sam", name="Beta")
    crew = add_crew_member(
        db,
        actor="sam",
        crew_id=int(crew["id"]),
        name="Jo",
        hourly_rate_cents=2500,
        overtime_multiplier_bp=20000,
    )
    member_id = int(crew["members"][0]["id"])
    assert crew["members"][0]["hourly_rate_cents"] == 2500
    updated = set_member_rate(db, actor="sam", member_id=member_id, hourly_rate_cents=2600)
    assert updated["hourly_rate_cents"] == 2600
    assert updated["overtime_multiplier_bp"] == 20000  # unchanged when omitted
    assert get_member(db, member_id)["crew_name"] == "Beta"
    with pytest.raises(ValidationError):
        set_member_rate(db, actor="sam", member_id=member_id, hourly_rate_cents=-1)
    with pytest.raises(ValidationError):
        set_member_rate(
            db,
            actor="sam",
            member_id=member_id,
            hourly_rate_cents=100,
            overtime_multiplier_bp=9000,
        )
