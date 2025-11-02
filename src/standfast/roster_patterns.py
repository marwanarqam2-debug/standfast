"""Shift patterns: same-day shifts with derived working minutes.

Split from :mod:`standfast.roster` at the pattern seam; periods
and assignments stay there. Patterns are retired, not deleted,
so historical assignments keep their meaning.
"""

from __future__ import annotations

import re
import sqlite3

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    choice_or_none,
    parse_time,
    require_actor,
    require_status,
    require_text,
    require_time_range,
)

_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,31}$")


def pattern_minutes(start_time: str, end_time: str, break_minutes: int) -> int:
    """Working minutes in a shift: span minus unpaid break."""
    start = int(start_time[:2]) * 60 + int(start_time[3:])
    end = int(end_time[:2]) * 60 + int(end_time[3:])
    return end - start - break_minutes


def create_pattern(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    start_time: str,
    end_time: str,
    break_minutes: int = 0,
) -> Row:
    actor = require_actor(actor)
    clean_code = code.strip().upper()
    if not _CODE_PATTERN.match(clean_code):
        raise ValidationError(
            f"pattern code must be uppercase letters, digits, - or _: {code!r}",
            code="shift_pattern_code_invalid",
        )
    clean_name = require_text(name, field="pattern name")
    clean_start = parse_time(start_time, field="start time")
    clean_end = parse_time(end_time, field="end time")
    require_time_range(clean_start, clean_end)
    if break_minutes < 0:
        raise ValidationError(
            f"break minutes must not be negative: {break_minutes}",
            code="shift_break_invalid",
        )
    if pattern_minutes(clean_start, clean_end, break_minutes) <= 0:
        raise ValidationError(
            "break minutes consume the whole shift; working minutes must be positive",
            code="shift_break_invalid",
        )
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM shift_patterns WHERE code = ?", (clean_code,)):
            raise ConflictError(
                f"shift pattern code {clean_code!r} already exists",
                code="shift_pattern_code_exists",
            )
        cursor = conn.execute(
            "INSERT INTO shift_patterns (code, name, start_time, end_time,"
            " break_minutes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (clean_code, clean_name, clean_start, clean_end, break_minutes, actor, db.now_iso()),
        )
        pattern_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "roster.pattern_create",
            "shift_pattern",
            pattern_id,
            {"code": clean_code},
        )
        return pattern_row(conn, pattern_id)


def pattern_row(conn: sqlite3.Connection, pattern_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM shift_patterns WHERE id = ?", (pattern_id,))
    if row is None:
        raise NotFoundError(
            f"shift pattern {pattern_id} does not exist", code="shift_pattern_not_found"
        )
    row["working_minutes"] = pattern_minutes(
        str(row["start_time"]), str(row["end_time"]), int(row["break_minutes"])
    )
    return row


def list_patterns(db: Database, *, status: str | None = None) -> list[Row]:
    clean = choice_or_none(status, ("active", "retired"), field="pattern status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM shift_patterns WHERE (? IS NULL OR status = ?) ORDER BY code",
            (clean, clean),
        )
    for row in rows:
        row["working_minutes"] = pattern_minutes(
            str(row["start_time"]), str(row["end_time"]), int(row["break_minutes"])
        )
    return rows


def retire_pattern(db: Database, *, actor: str, pattern_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        pattern = pattern_row(conn, pattern_id)
        require_status(
            pattern,
            ("active",),
            f"shift pattern {pattern['code']} is {pattern['status']}",
            code="shift_pattern_not_active",
        )
        conn.execute("UPDATE shift_patterns SET status = 'retired' WHERE id = ?", (pattern_id,))
        db.audit(
            conn,
            actor,
            "roster.pattern_retire",
            "shift_pattern",
            pattern_id,
            {"code": pattern["code"]},
        )
        return pattern_row(conn, pattern_id)
