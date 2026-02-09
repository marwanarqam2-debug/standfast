"""Migration 61: competency tables, draft sessions, upgrade path."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def _seed_course_and_member(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO training_courses (code, title, duration_minutes, created_by,"
        " created_at) VALUES ('TG20', 'TG20 awareness', 240, 'sam', '2026-12-27')"
    )
    conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', '2026-12-27')")
    conn.execute(
        "INSERT INTO crew_members (crew_id, name, role, created_at)"
        " VALUES (1, 'Jo', 'scaffolder', '2026-12-27')"
    )


def test_competency_tables_accept_valid_rows(db: Database) -> None:
    with db.transaction() as conn:
        _seed_course_and_member(conn)
        conn.execute(
            "INSERT INTO competency_requirements (role, course_id, required_level,"
            " created_by, created_at) VALUES ('scaffolder', 1, 2, 'sam', '2026-12-27')"
        )
        conn.execute(
            "INSERT INTO competency_assessments (member_id, course_id, level,"
            " assessed_on, expires_on, assessor, created_by, created_at)"
            " VALUES (1, 1, 2, '2026-12-01', '2027-12-01', 'pat', 'sam', '2026-12-27')"
        )
        conn.execute(
            "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time,"
            " capacity, status, created_by, created_at)"
            " VALUES (1, '2027-01-10', '09:00', '13:00', 8, 'draft', 'sam', '2026-12-27')"
        )
    with db.read() as conn:
        assert fetch_one(conn, "SELECT COUNT(*) AS n FROM competency_requirements") == {"n": 1}
        assert fetch_one(conn, "SELECT status FROM training_sessions") == {"status": "draft"}


def test_competency_constraints_reject_bad_rows(db: Database) -> None:
    with db.transaction() as conn:
        _seed_course_and_member(conn)
    inserts = [
        # unknown role
        "INSERT INTO competency_requirements (role, course_id, required_level,"
        " created_by, created_at) VALUES ('manager', 1, 2, 'sam', '2026-12-27')",
        # level out of range
        "INSERT INTO competency_requirements (role, course_id, required_level,"
        " created_by, created_at) VALUES ('scaffolder', 1, 4, 'sam', '2026-12-27')",
        # expiry before assessment
        "INSERT INTO competency_assessments (member_id, course_id, level, assessed_on,"
        " expires_on, assessor, created_by, created_at)"
        " VALUES (1, 1, 1, '2026-12-02', '2026-12-01', 'pat', 'sam', '2026-12-27')",
        # unknown session status still refused after widening
        "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time,"
        " capacity, status, created_by, created_at)"
        " VALUES (1, '2027-01-10', '09:00', '13:00', 8, 'proposed', 'sam', '2026-12-27')",
    ]
    for sql in inserts:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


def test_migration_61_upgrades_v60_database_keeping_sessions(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 60:
            break
        for statement in script.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-27')", (version,))
    _seed_course_and_member(conn)
    conn.execute(
        "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time,"
        " capacity, status, created_by, created_at)"
        " VALUES (1, '2027-01-10', '09:00', '13:00', 8, 'scheduled', 'sam', '2026-12-27')"
    )
    conn.execute(
        "INSERT INTO training_bookings (session_id, member_id, status, booked_by, booked_at)"
        " VALUES (1, 1, 'booked', 'sam', '2026-12-27')"
    )
    conn.commit()
    conn.close()
    database = Database(path)
    assert database.initialise() == MIGRATIONS[-1][0]
    with database.read() as read_conn:
        rows = fetch_all(read_conn, "SELECT id, status, capacity FROM training_sessions")
        assert rows == [{"id": 1, "status": "scheduled", "capacity": 8}]
        assert fetch_one(read_conn, "SELECT COUNT(*) AS n FROM training_bookings") == {"n": 1}
        assert fetch_one(read_conn, "SELECT COUNT(*) AS n FROM competency_requirements") == {"n": 0}
        assert read_conn.execute("PRAGMA foreign_key_check").fetchall() == []
