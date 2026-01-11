"""Competency requirements and assessments.

A requirement says a role needs a course at a level: 1 awareness,
2 practitioner, 3 advanced. Requirements are configured data --
with none configured there are no gaps, the same opt-in rule as
certification requirements, so existing yards are grandfathered
until they state a matrix.

An assessment is append-only evidence that a member was assessed
at a level on a date, optionally expiring. The latest assessment
on or before a date is the member's position: a reassessment can
lower the held level, and an expired latest assessment holds
nothing. Attendance is not assessment -- completing a session
writes a training record, never an assessment, so the gap report
cannot be satisfied by merely turning up.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.training_courses import course_by_code
from standfast.validate import optional_text, require_actor, require_choice, require_text
from standfast.workforce import CREW_ROLES, member_row

LEVELS = (1, 2, 3)
LEVEL_NAMES = {1: "awareness", 2: "practitioner", 3: "advanced"}

_REQUIREMENT_SELECT = (
    "SELECT r.*, c.code AS course_code, c.title AS course_title"
    " FROM competency_requirements r JOIN training_courses c ON c.id = r.course_id"
)
_ASSESSMENT_SELECT = (
    "SELECT a.*, m.name AS member_name, m.role AS member_role,"
    " c.code AS course_code, c.title AS course_title"
    " FROM competency_assessments a"
    " JOIN crew_members m ON m.id = a.member_id"
    " JOIN training_courses c ON c.id = a.course_id"
)


def require_level(level: int, *, field: str = "level") -> int:
    if level not in LEVELS:
        raise ValidationError(
            f"{field} must be 1 (awareness), 2 (practitioner) or 3 (advanced): {level}",
            code="competency_level_invalid",
        )
    return level


def requirement_row(conn: sqlite3.Connection, requirement_id: int) -> Row:
    return require_row(
        conn,
        _REQUIREMENT_SELECT + " WHERE r.id = ?",
        (requirement_id,),
        f"competency requirement {requirement_id} does not exist",
        code="competency_requirement_not_found",
    )


def _decorate_requirement(row: Row) -> Row:
    row["required_level_name"] = LEVEL_NAMES[int(row["required_level"])]
    return row


def set_requirement(
    db: Database,
    *,
    actor: str,
    role: str,
    course_code: str,
    required_level: int,
    notes: str | None = None,
) -> Row:
    """State (or restate) the level a role needs for a course.

    One row per (role, course): restating updates the level in
    place and audits both values, so the matrix history is in the
    audit trail rather than in duplicate rows.
    """
    actor = require_actor(actor)
    clean_role = require_choice(role, CREW_ROLES, field="role")
    level = require_level(required_level, field="required level")
    clean_notes = optional_text(notes, field="notes")
    with db.transaction() as conn:
        course = course_by_code(conn, course_code)
        existing = fetch_one(
            conn,
            "SELECT * FROM competency_requirements WHERE role = ? AND course_id = ?",
            (clean_role, int(course["id"])),
        )
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO competency_requirements (role, course_id, required_level,"
                " notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (clean_role, int(course["id"]), level, clean_notes, actor, db.now_iso()),
            )
            requirement_id = int(cursor.lastrowid or 0)
            previous = None
        else:
            requirement_id = int(existing["id"])
            previous = int(existing["required_level"])
            conn.execute(
                "UPDATE competency_requirements SET required_level = ?, notes = ? WHERE id = ?",
                (level, clean_notes, requirement_id),
            )
        db.audit(
            conn,
            actor,
            "competency.requirement_set",
            "competency_requirement",
            requirement_id,
            {
                "role": clean_role,
                "course": course["code"],
                "required_level": level,
                "previous_level": previous,
            },
        )
        return _decorate_requirement(requirement_row(conn, requirement_id))


def remove_requirement(db: Database, *, actor: str, requirement_id: int) -> Row:
    """Remove a requirement; the audit trail keeps what was removed."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = requirement_row(conn, requirement_id)
        conn.execute("DELETE FROM competency_requirements WHERE id = ?", (requirement_id,))
        db.audit(
            conn,
            actor,
            "competency.requirement_remove",
            "competency_requirement",
            requirement_id,
            {
                "role": row["role"],
                "course": row["course_code"],
                "required_level": int(row["required_level"]),
            },
        )
        return _decorate_requirement(row)


def list_requirements(
    db: Database, *, role: str | None = None, course_code: str | None = None
) -> list[Row]:
    clean_role = require_choice(role, CREW_ROLES, field="role") if role is not None else None
    with db.read() as conn:
        course_id = None
        if course_code is not None:
            course_id = int(course_by_code(conn, course_code)["id"])
        rows = fetch_all(
            conn,
            _REQUIREMENT_SELECT
            + " WHERE (? IS NULL OR r.role = ?) AND (? IS NULL OR r.course_id = ?)"
            " ORDER BY r.role, c.code",
            (clean_role, clean_role, course_id, course_id),
        )
    return [_decorate_requirement(row) for row in rows]


def record_assessment(
    db: Database,
    *,
    actor: str,
    member_id: int,
    course_code: str,
    level: int,
    assessed_on: date,
    assessor: str,
    expires_on: date | None = None,
    evidence: str | None = None,
) -> Row:
    """Record one assessment; append-only, never edited in place."""
    actor = require_actor(actor)
    clean_level = require_level(level)
    clean_assessor = require_text(assessor, field="assessor", max_length=100)
    if expires_on is not None and expires_on < assessed_on:
        raise ValidationError(
            f"expiry {expires_on.isoformat()} is before assessment {assessed_on.isoformat()}",
            code="competency_expiry_before_assessment",
        )
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        if not member["active"]:
            raise StateError(
                f"{member['name']} is not an active crew member",
                code="crew_member_inactive",
            )
        course = course_by_code(conn, course_code)
        cursor = conn.execute(
            "INSERT INTO competency_assessments (member_id, course_id, level,"
            " assessed_on, expires_on, assessor, evidence, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                int(course["id"]),
                clean_level,
                assessed_on.isoformat(),
                expires_on.isoformat() if expires_on else None,
                clean_assessor,
                optional_text(evidence, field="evidence"),
                actor,
                db.now_iso(),
            ),
        )
        assessment_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "competency.assessment_record",
            "competency_assessment",
            assessment_id,
            {
                "member": member["name"],
                "course": course["code"],
                "level": clean_level,
                "assessed_on": assessed_on.isoformat(),
                "expires_on": expires_on.isoformat() if expires_on else None,
            },
        )
        return _decorate_assessment(
            require_row(
                conn,
                _ASSESSMENT_SELECT + " WHERE a.id = ?",
                (assessment_id,),
                f"competency assessment {assessment_id} does not exist",
                code="competency_assessment_not_found",
            )
        )


def _decorate_assessment(row: Row) -> Row:
    row["level_name"] = LEVEL_NAMES[int(row["level"])]
    return row


def list_assessments(
    db: Database,
    *,
    member_id: int | None = None,
    course_code: str | None = None,
) -> list[Row]:
    with db.read() as conn:
        if member_id is not None:
            member_row(conn, member_id)
        course_id = None
        if course_code is not None:
            course_id = int(course_by_code(conn, course_code)["id"])
        rows = fetch_all(
            conn,
            _ASSESSMENT_SELECT
            + " WHERE (? IS NULL OR a.member_id = ?) AND (? IS NULL OR a.course_id = ?)"
            " ORDER BY a.assessed_on DESC, a.id DESC",
            (member_id, member_id, course_id, course_id),
        )
    return [_decorate_assessment(row) for row in rows]


def latest_assessments(conn: sqlite3.Connection, *, as_of: date) -> dict[tuple[int, int], Row]:
    """Latest assessment per (member, course) on or before ``as_of``.

    One set-based query; ties on the same day break by id, so the
    last recorded assessment that day is the position.
    """
    rows = fetch_all(
        conn,
        _ASSESSMENT_SELECT + " WHERE a.assessed_on <= ? ORDER BY a.assessed_on, a.id",
        (as_of.isoformat(),),
    )
    latest: dict[tuple[int, int], Row] = {}
    for row in rows:
        latest[(int(row["member_id"]), int(row["course_id"]))] = row
    return latest


def held_level(assessment: Row | None, *, as_of: date) -> tuple[int, str]:
    """(held level, state) for a latest assessment at ``as_of``.

    States: ``missing`` (never assessed), ``expired`` (latest
    assessment lapsed -- holds nothing), ``held``.
    """
    if assessment is None:
        return 0, "missing"
    expires = assessment["expires_on"]
    if expires is not None and date.fromisoformat(str(expires)) < as_of:
        return 0, "expired"
    return int(assessment["level"]), "held"


__all__ = [
    "LEVELS",
    "LEVEL_NAMES",
    "held_level",
    "latest_assessments",
    "list_assessments",
    "list_requirements",
    "record_assessment",
    "remove_requirement",
    "require_level",
    "requirement_row",
    "set_requirement",
]
