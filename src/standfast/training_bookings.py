"""Training bookings: capacity, waitlist and promotion.

Booking a full session waitlists rather than refusing -- the
operator sees demand, and cancelling a booked place promotes the
earliest waitlisted member in the same transaction. A member can
hold one live booking per session (schema-enforced), must be
active, and cannot book a session that has already started or
been cancelled/completed. Clash with another booked session on
the same day at overlapping times is refused with the clash named:
a scaffolder cannot be in two classrooms at once.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.certifications import member_row
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.training_courses import session_row
from standfast.validate import require_actor, require_choice, require_text

BOOKING_STATUSES = ("booked", "waitlisted", "cancelled", "attended", "no_show")

_BOOKING_SELECT = (
    "SELECT b.*, m.name AS member_name, m.role AS member_role,"
    " s.starts_on, s.start_time, s.end_time, c.code AS course_code,"
    " c.title AS course_title"
    " FROM training_bookings b"
    " JOIN crew_members m ON m.id = b.member_id"
    " JOIN training_sessions s ON s.id = b.session_id"
    " JOIN training_courses c ON c.id = s.course_id"
)


def booking_row(conn: sqlite3.Connection, booking_id: int) -> Row:
    row = require_row(
        conn,
        _BOOKING_SELECT + " WHERE b.id = ?",
        (booking_id,),
        f"training booking {booking_id} does not exist",
        code="training_booking_not_found",
    )
    if row["status"] == "waitlisted":
        ahead = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM training_bookings"
            " WHERE session_id = ? AND status = 'waitlisted' AND id < ?",
            (int(row["session_id"]), booking_id),
        )
        row["waitlist_position"] = int(ahead["n"]) + 1 if ahead else 1
    else:
        row["waitlist_position"] = None
    return row


def book_member(
    db: Database,
    *,
    actor: str,
    session_id: int,
    member_id: int,
    today: date | None = None,
) -> Row:
    actor = require_actor(actor)
    effective_today = today or date.today()
    with db.transaction() as conn:
        session = session_row(conn, session_id)
        if session["status"] != "scheduled":
            raise StateError(
                f"training session {session_id} is {session['status']} and takes no bookings",
                code="training_session_not_scheduled",
            )
        if date.fromisoformat(str(session["starts_on"])) < effective_today:
            raise ValidationError(
                f"training session {session_id} started on {session['starts_on']};"
                " booking in the past is refused",
                code="training_session_past",
            )
        member = member_row(conn, member_id)
        if not member["active"]:
            raise StateError(
                f"{member['name']} is not an active crew member",
                code="crew_member_inactive",
            )
        existing = fetch_one(
            conn,
            "SELECT id, status FROM training_bookings"
            " WHERE session_id = ? AND member_id = ? AND status != 'cancelled'",
            (session_id, member_id),
        )
        if existing is not None:
            raise ConflictError(
                f"{member['name']} already has a {existing['status']} booking"
                f" on session {session_id}",
                code="training_booking_exists",
            )
        clash = fetch_one(
            conn,
            "SELECT s.id, c.code FROM training_bookings b"
            " JOIN training_sessions s ON s.id = b.session_id"
            " JOIN training_courses c ON c.id = s.course_id"
            " WHERE b.member_id = ? AND b.status = 'booked' AND s.status = 'scheduled'"
            " AND s.starts_on = ? AND s.start_time < ? AND ? < s.end_time",
            (
                member_id,
                session["starts_on"],
                session["end_time"],
                session["start_time"],
            ),
        )
        if clash is not None:
            raise ConflictError(
                f"{member['name']} is already booked on {clash['code']}"
                f" (session {clash['id']}) at an overlapping time",
                code="training_booking_clash",
            )
        status = "booked" if int(session["places_left"]) > 0 else "waitlisted"
        cursor = conn.execute(
            "INSERT INTO training_bookings (session_id, member_id, status, booked_by, booked_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (session_id, member_id, status, actor, db.now_iso()),
        )
        booking_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="training.book",
            entity_type="training_booking",
            entity_id=booking_id,
            detail={
                "session_id": session_id,
                "course": session["course_code"],
                "member": member["name"],
                "status": status,
            },
        )
        return booking_row(conn, booking_id)


def cancel_booking(db: Database, *, actor: str, booking_id: int, reason: str) -> Row:
    """Cancel a live booking; a freed place promotes the waitlist head."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        booking = booking_row(conn, booking_id)
        if booking["status"] not in ("booked", "waitlisted"):
            raise StateError(
                f"training booking {booking_id} is {booking['status']} and cannot be cancelled",
                code="training_booking_not_cancellable",
            )
        was_booked = booking["status"] == "booked"
        conn.execute(
            "UPDATE training_bookings SET status = 'cancelled', cancel_reason = ?,"
            " decided_by = ?, decided_at = ? WHERE id = ?",
            (clean_reason, actor, db.now_iso(), booking_id),
        )
        promoted: Row | None = None
        if was_booked:
            head = fetch_one(
                conn,
                "SELECT id FROM training_bookings WHERE session_id = ?"
                " AND status = 'waitlisted' ORDER BY id LIMIT 1",
                (int(booking["session_id"]),),
            )
            if head is not None:
                conn.execute(
                    "UPDATE training_bookings SET status = 'booked', decided_by = ?,"
                    " decided_at = ? WHERE id = ?",
                    (actor, db.now_iso(), int(head["id"])),
                )
                promoted = booking_row(conn, int(head["id"]))
        db.audit(
            conn,
            actor=actor,
            action="training.booking_cancel",
            entity_type="training_booking",
            entity_id=booking_id,
            detail={
                "member": booking["member_name"],
                "course": booking["course_code"],
                "reason": clean_reason,
                "promoted_member": promoted["member_name"] if promoted else None,
            },
        )
        result = booking_row(conn, booking_id)
        result["promoted"] = promoted
        return result


def list_bookings(
    db: Database,
    *,
    session_id: int | None = None,
    member_id: int | None = None,
    status: str | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, BOOKING_STATUSES, field="booking status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _BOOKING_SELECT
            + " WHERE (? IS NULL OR b.session_id = ?) AND (? IS NULL OR b.member_id = ?)"
            " AND (? IS NULL OR b.status = ?) ORDER BY s.starts_on, b.id",
            (session_id, session_id, member_id, member_id, status, status),
        )
    # Waitlist positions from the fetched rows, no per-row query.
    positions: dict[int, int] = {}
    for row in sorted(rows, key=lambda r: int(r["id"])):
        if row["status"] == "waitlisted":
            session_key = int(row["session_id"])
            positions[session_key] = positions.get(session_key, 0) + 1
            row["waitlist_position"] = positions[session_key]
        else:
            row["waitlist_position"] = None
    return rows


def get_booking(db: Database, booking_id: int) -> Row:
    with db.read() as conn:
        return booking_row(conn, booking_id)
