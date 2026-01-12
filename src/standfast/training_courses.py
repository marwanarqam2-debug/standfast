"""Training courses and scheduled sessions.

The catalogue half of training planning. A course may support a
certification type (the card a pass can lead to) and carry its own
validity cycle for the training record a completed session writes.
Sessions are dated, timed and capacity-bound; bookings live in
:mod:`standfast.training_bookings`, completion in
:mod:`standfast.training_completion`.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.certification_types import certification_type_by_code
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import (
    optional_text,
    parse_time,
    require_actor,
    require_choice,
    require_sku,
    require_text,
    require_time_range,
)

COURSE_STATUSES = ("active", "inactive")
SESSION_STATUSES = ("draft", "scheduled", "completed", "cancelled")

_COURSE_SELECT = (
    "SELECT c.*, t.code AS certification_code FROM training_courses c"
    " LEFT JOIN certification_types t ON t.id = c.certification_type_id"
)
_SESSION_SELECT = (
    "SELECT s.*, c.code AS course_code, c.title AS course_title,"
    " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
    "   AND b.status = 'booked') AS booked_count,"
    " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
    "   AND b.status = 'waitlisted') AS waitlist_count"
    " FROM training_sessions s JOIN training_courses c ON c.id = s.course_id"
)


def course_row(conn: sqlite3.Connection, course_id: int) -> Row:
    return require_row(
        conn,
        _COURSE_SELECT + " WHERE c.id = ?",
        (course_id,),
        f"training course {course_id} does not exist",
        code="training_course_not_found",
    )


def course_by_code(conn: sqlite3.Connection, code: str) -> Row:
    clean = require_sku(code)
    return require_row(
        conn,
        _COURSE_SELECT + " WHERE c.code = ?",
        (clean,),
        f"training course {clean} does not exist",
        code="training_course_not_found",
    )


def session_row(conn: sqlite3.Connection, session_id: int) -> Row:
    row = require_row(
        conn,
        _SESSION_SELECT + " WHERE s.id = ?",
        (session_id,),
        f"training session {session_id} does not exist",
        code="training_session_not_found",
    )
    row["places_left"] = max(0, int(row["capacity"]) - int(row["booked_count"]))
    return row


def create_course(
    db: Database,
    *,
    actor: str,
    code: str,
    title: str,
    duration_minutes: int,
    provider: str | None = None,
    certification_code: str | None = None,
    validity_months: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_sku(code)
    clean_title = require_text(title, field="course title")
    if duration_minutes <= 0:
        raise ValidationError(
            f"duration must be positive minutes: {duration_minutes}",
            code="training_duration_invalid",
        )
    if validity_months is not None and validity_months <= 0:
        raise ValidationError(
            f"validity must be positive months: {validity_months}",
            code="training_validity_invalid",
        )
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM training_courses WHERE code = ?", (clean_code,))
        if existing is not None:
            raise ConflictError(
                f"training course {clean_code} already exists",
                code="training_course_exists",
            )
        type_id = None
        if certification_code is not None:
            type_id = int(certification_type_by_code(conn, certification_code)["id"])
        cursor = conn.execute(
            "INSERT INTO training_courses (code, title, provider, certification_type_id,"
            " duration_minutes, validity_months, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_title,
                optional_text(provider, field="provider", max_length=100),
                type_id,
                duration_minutes,
                validity_months,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        course_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "training.course_create",
            "training_course",
            course_id,
            {"code": clean_code, "title": clean_title},
        )
        return course_row(conn, course_id)


def list_courses(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, COURSE_STATUSES, field="course status")
    with db.read() as conn:
        return fetch_all(
            conn,
            _COURSE_SELECT + " WHERE (? IS NULL OR c.status = ?) ORDER BY c.code",
            (status, status),
        )


def get_course(db: Database, course_id: int) -> Row:
    with db.read() as conn:
        return course_row(conn, course_id)


def set_course_status(db: Database, *, actor: str, course_id: int, status: str) -> Row:
    actor = require_actor(actor)
    clean_status = require_choice(status, COURSE_STATUSES, field="course status")
    with db.transaction() as conn:
        current = course_row(conn, course_id)
        if current["status"] == clean_status:
            raise ConflictError(
                f"training course {current['code']} is already {clean_status}",
                code="training_course_status_unchanged",
            )
        conn.execute(
            "UPDATE training_courses SET status = ? WHERE id = ?", (clean_status, course_id)
        )
        db.audit(
            conn,
            actor,
            "training.course_status",
            "training_course",
            course_id,
            {"code": current["code"], "status": clean_status},
        )
        return course_row(conn, course_id)


def schedule_session(
    db: Database,
    *,
    actor: str,
    course_code: str,
    starts_on: date,
    start_time: str,
    end_time: str,
    capacity: int,
    location: str | None = None,
    trainer: str | None = None,
    notes: str | None = None,
    draft: bool = False,
) -> Row:
    actor = require_actor(actor)
    clean_start = parse_time(start_time)
    clean_end = parse_time(end_time)
    require_time_range(clean_start, clean_end)
    if capacity <= 0:
        raise ValidationError(
            f"capacity must be positive: {capacity}", code="training_capacity_invalid"
        )
    with db.transaction() as conn:
        course = course_by_code(conn, course_code)
        if course["status"] != "active":
            raise StateError(
                f"training course {course['code']} is inactive; reactivate it first",
                code="training_course_inactive",
            )
        cursor = conn.execute(
            "INSERT INTO training_sessions (course_id, starts_on, start_time, end_time,"
            " location, trainer, capacity, status, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(course["id"]),
                starts_on.isoformat(),
                clean_start,
                clean_end,
                optional_text(location, field="location", max_length=200),
                optional_text(trainer, field="trainer", max_length=100),
                capacity,
                "draft" if draft else "scheduled",
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        session_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "training.session_schedule",
            "training_session",
            session_id,
            {
                "course": course["code"],
                "starts_on": starts_on.isoformat(),
                "capacity": capacity,
                "draft": draft,
            },
        )
        return session_row(conn, session_id)


def list_sessions(
    db: Database,
    *,
    status: str | None = None,
    course_code: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, SESSION_STATUSES, field="session status")
    with db.read() as conn:
        course_id = None
        if course_code is not None:
            course_id = int(course_by_code(conn, course_code)["id"])
        rows = fetch_all(
            conn,
            _SESSION_SELECT
            + " WHERE (? IS NULL OR s.status = ?) AND (? IS NULL OR s.course_id = ?)"
            " AND (? IS NULL OR s.starts_on >= ?) AND (? IS NULL OR s.starts_on <= ?)"
            " ORDER BY s.starts_on, s.start_time, s.id",
            (
                status,
                status,
                course_id,
                course_id,
                from_date.isoformat() if from_date else None,
                from_date.isoformat() if from_date else None,
                to_date.isoformat() if to_date else None,
                to_date.isoformat() if to_date else None,
            ),
        )
    for row in rows:
        row["places_left"] = max(0, int(row["capacity"]) - int(row["booked_count"]))
    return rows


def get_session(db: Database, session_id: int) -> Row:
    with db.read() as conn:
        row = session_row(conn, session_id)
        row["bookings"] = fetch_all(
            conn,
            "SELECT b.*, m.name AS member_name, m.role AS member_role"
            " FROM training_bookings b JOIN crew_members m ON m.id = b.member_id"
            " WHERE b.session_id = ? ORDER BY b.id",
            (session_id,),
        )
        return row


def cancel_session(db: Database, *, actor: str, session_id: int, reason: str) -> Row:
    """Cancel a draft or scheduled session and every live booking."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        session = session_row(conn, session_id)
        if session["status"] not in ("draft", "scheduled"):
            raise StateError(
                f"training session {session_id} is {session['status']} and cannot be cancelled",
                code="training_session_not_scheduled",
            )
        cancelled = conn.execute(
            "UPDATE training_bookings SET status = 'cancelled', cancel_reason = ?,"
            " decided_by = ?, decided_at = ?"
            " WHERE session_id = ? AND status IN ('booked', 'waitlisted')",
            (f"session cancelled: {clean_reason}", actor, db.now_iso(), session_id),
        ).rowcount
        conn.execute(
            "UPDATE training_sessions SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, session_id),
        )
        db.audit(
            conn,
            actor,
            "training.session_cancel",
            "training_session",
            session_id,
            {
                "course": session["course_code"],
                "reason": clean_reason,
                "bookings_cancelled": cancelled,
            },
        )
        return session_row(conn, session_id)


def reschedule_session(
    db: Database,
    *,
    actor: str,
    session_id: int,
    starts_on: date,
    start_time: str,
    end_time: str,
    reason: str,
) -> Row:
    """Move a scheduled session, re-checking every booked member.

    Waitlisted members do not block the move (they hold no place
    yet); a booked member who would clash with another booked
    session at the new time refuses the whole reschedule, named.
    """
    actor = require_actor(actor)
    clean_start = parse_time(start_time)
    clean_end = parse_time(end_time)
    require_time_range(clean_start, clean_end)
    clean_reason = require_text(reason, field="reschedule reason")
    with db.transaction() as conn:
        session = session_row(conn, session_id)
        if session["status"] not in ("draft", "scheduled"):
            raise StateError(
                f"training session {session_id} is {session['status']} and cannot be rescheduled",
                code="training_session_not_scheduled",
            )
        clash = fetch_one(
            conn,
            "SELECT m.name AS member_name, c.code AS code, s.id AS id"
            " FROM training_bookings b"
            " JOIN crew_members m ON m.id = b.member_id"
            " JOIN training_bookings other"
            "   ON other.member_id = b.member_id AND other.status = 'booked'"
            " JOIN training_sessions s ON s.id = other.session_id"
            " JOIN training_courses c ON c.id = s.course_id"
            " WHERE b.session_id = ? AND b.status = 'booked'"
            " AND s.id != ? AND s.status = 'scheduled' AND s.starts_on = ?"
            " AND s.start_time < ? AND ? < s.end_time"
            " ORDER BY m.name, s.id LIMIT 1",
            (
                session_id,
                session_id,
                starts_on.isoformat(),
                clean_end,
                clean_start,
            ),
        )
        if clash is not None:
            raise ConflictError(
                f"{clash['member_name']} is already booked on {clash['code']}"
                f" (session {clash['id']}) at an overlapping time",
                code="training_booking_clash",
            )
        conn.execute(
            "UPDATE training_sessions SET starts_on = ?, start_time = ?, end_time = ? WHERE id = ?",
            (starts_on.isoformat(), clean_start, clean_end, session_id),
        )
        db.audit(
            conn,
            actor,
            "training.session_reschedule",
            "training_session",
            session_id,
            {
                "course": session["course_code"],
                "from": f"{session['starts_on']} {session['start_time']}",
                "to": f"{starts_on.isoformat()} {clean_start}",
                "reason": clean_reason,
            },
        )
        return session_row(conn, session_id)


def publish_session(db: Database, *, actor: str, session_id: int) -> Row:
    """Confirm a draft session: draft -> scheduled, bookings stand.

    Publishing is the point the date becomes a commitment, so a
    draft whose date has already passed refuses rather than
    silently becoming a scheduled session in the past.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        session = session_row(conn, session_id)
        if session["status"] != "draft":
            raise StateError(
                f"training session {session_id} is {session['status']};"
                " only a draft can be published",
                code="training_session_not_draft",
            )
        if date.fromisoformat(str(session["starts_on"])) < date.today():
            raise ValidationError(
                f"training session {session_id} starts on {session['starts_on']},"
                " in the past; reschedule the draft before publishing",
                code="training_session_past",
            )
        conn.execute(
            "UPDATE training_sessions SET status = 'scheduled' WHERE id = ?", (session_id,)
        )
        db.audit(
            conn,
            actor,
            "training.session_publish",
            "training_session",
            session_id,
            {"course": session["course_code"], "starts_on": session["starts_on"]},
        )
        return session_row(conn, session_id)
