"""Migration 33: training planning schema constraints."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def _course(db: Database) -> int:
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO training_courses (code, title, duration_minutes, created_by, created_at)"
            " VALUES ('WAH', 'Working at height', 480, 'sam', '2026-01-01')"
        )
        return int(cursor.lastrowid or 0)


def test_training_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"training_courses", "training_sessions", "training_bookings"} <= tables


def test_session_time_and_status_coherence(db: Database) -> None:
    course_id = _course(db)
    insert = (
        "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time, capacity,"
        " created_by, created_at) VALUES (?, '2026-02-01', ?, ?, 10, 'sam', '2026-01-01')"
    )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(insert, (course_id, "17:00", "09:00"))
    with db.transaction() as conn:
        cursor = conn.execute(insert, (course_id, "09:00", "17:00"))
        session_id = int(cursor.lastrowid or 0)
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE training_sessions SET status = 'cancelled' WHERE id = ?", (session_id,)
        )
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE training_sessions SET status = 'completed' WHERE id = ?", (session_id,)
        )


def test_booking_live_unique_and_result_coherence(db: Database) -> None:
    course_id = _course(db)
    with db.transaction() as conn:
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', '2026-01-01')")
        crew_id = int(conn.execute("SELECT MAX(id) FROM crews").fetchone()[0])
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, role, created_at)"
            " VALUES (?, 'Jo', 'scaffolder', '2026-01-01')",
            (crew_id,),
        )
        member_id = int(conn.execute("SELECT MAX(id) FROM crew_members").fetchone()[0])
        cursor = conn.execute(
            "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time,"
            " capacity, created_by, created_at)"
            " VALUES (?, '2026-02-01', '09:00', '17:00', 1, 'sam', '2026-01-01')",
            (course_id,),
        )
        session_id = int(cursor.lastrowid or 0)
        booking = (
            "INSERT INTO training_bookings (session_id, member_id, booked_by, booked_at)"
            " VALUES (?, ?, 'sam', '2026-01-01')"
        )
        conn.execute(booking, (session_id, member_id))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(booking, (session_id, member_id))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE training_bookings SET result = 'pass' WHERE session_id = ?", (session_id,)
        )
