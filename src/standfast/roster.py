"""Crew rostering: periods, shift patterns, assignments.

A period is planned in draft and published by someone other
than its creator; publishing refuses while rest-rule violations
exist (see :mod:`standfast.roster_reports`), so a published
roster is one that was checked, not merely saved. Assignments
state work or rest for each member-day explicitly. Rotation
application fills a member's days from a work/rest cycle in one
transaction and refuses to overwrite existing assignments --
replanning is delete-then-apply, visible in the audit trail.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    choice_or_none,
    optional_text,
    parse_time,
    require_actor,
    require_date_not_before,
    require_segregated,
    require_status,
    require_text,
    require_time_range,
)
from standfast.workforce import member_row

PERIOD_STATUSES = ("draft", "published", "archived")
_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,31}$")
MAX_PERIOD_DAYS = 92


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


def create_period(
    db: Database,
    *,
    actor: str,
    name: str,
    starts_on: date,
    ends_on: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="period name")
    require_date_not_before(
        ends_on,
        starts_on.isoformat(),
        f"period ends {ends_on.isoformat()} before it starts {starts_on.isoformat()}",
        code="roster_period_range_invalid",
    )
    if (ends_on - starts_on).days + 1 > MAX_PERIOD_DAYS:
        raise ValidationError(
            f"a roster period spans at most {MAX_PERIOD_DAYS} days",
            code="roster_period_too_long",
        )
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO roster_periods (reference, name, starts_on, ends_on,"
            " created_by, notes, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                starts_on.isoformat(),
                ends_on.isoformat(),
                actor,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        period_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "roster_periods", period_id, "ROS")
        db.audit(
            conn,
            actor,
            "roster.period_create",
            "roster_period",
            period_id,
            {"reference": reference, "name": clean_name},
        )
        return period_row(conn, period_id)


def period_row(conn: sqlite3.Connection, period_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT p.*, (SELECT COUNT(*) FROM roster_assignments a"
        "  WHERE a.period_id = p.id) AS assignment_count,"
        " (SELECT COUNT(DISTINCT a.member_id) FROM roster_assignments a"
        "  WHERE a.period_id = p.id) AS member_count"
        " FROM roster_periods p WHERE p.id = ?",
        (period_id,),
    )
    if row is None:
        raise NotFoundError(
            f"roster period {period_id} does not exist", code="roster_period_not_found"
        )
    row["assignments"] = fetch_all(
        conn,
        "SELECT a.*, m.name AS member_name, s.code AS pattern_code,"
        " s.start_time, s.end_time, s.break_minutes"
        " FROM roster_assignments a JOIN crew_members m ON m.id = a.member_id"
        " LEFT JOIN shift_patterns s ON s.id = a.pattern_id"
        " WHERE a.period_id = ? ORDER BY a.work_date, m.name",
        (period_id,),
    )
    for assignment in row["assignments"]:
        assignment["working_minutes"] = (
            pattern_minutes(
                str(assignment["start_time"]),
                str(assignment["end_time"]),
                int(assignment["break_minutes"]),
            )
            if assignment["kind"] == "work"
            else 0
        )
    return row


def get_period(db: Database, period_id: int) -> Row:
    with db.read() as conn:
        return period_row(conn, period_id)


def list_periods(db: Database, *, status: str | None = None) -> list[Row]:
    clean = choice_or_none(status, PERIOD_STATUSES, field="period status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT p.*, (SELECT COUNT(*) FROM roster_assignments a"
            "  WHERE a.period_id = p.id) AS assignment_count"
            " FROM roster_periods p WHERE (? IS NULL OR p.status = ?)"
            " ORDER BY p.starts_on, p.id",
            (clean, clean),
        )


def _draft_period(conn: sqlite3.Connection, period_id: int, action: str) -> Row:
    period = period_row(conn, period_id)
    require_status(
        period,
        ("draft",),
        f"roster period {period['reference']} is {period['status']};"
        f" only a draft period can {action}",
        code="roster_period_not_draft",
    )
    return period


def _check_day(period: Row, work_date: date) -> None:
    if not str(period["starts_on"]) <= work_date.isoformat() <= str(period["ends_on"]):
        raise ValidationError(
            f"{work_date.isoformat()} is outside period {period['reference']}"
            f" ({period['starts_on']} to {period['ends_on']})",
            code="roster_date_outside_period",
        )


def assign_day(
    db: Database,
    *,
    actor: str,
    period_id: int,
    member_id: int,
    work_date: date,
    pattern_id: int | None = None,
    rest: bool = False,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    if rest == (pattern_id is not None):
        raise ValidationError(
            "an assignment is either work with a pattern or a rest day, not both/neither",
            code="roster_assignment_kind_invalid",
        )
    with db.transaction() as conn:
        period = _draft_period(conn, period_id, "be assigned")
        _check_day(period, work_date)
        member = member_row(conn, member_id)
        if not int(member["active"]):
            raise StateError(
                f"crew member {member['name']} is inactive and cannot be rostered",
                code="roster_member_inactive",
            )
        if pattern_id is not None:
            pattern = pattern_row(conn, pattern_id)
            require_status(
                pattern,
                ("active",),
                f"shift pattern {pattern['code']} is retired",
                code="shift_pattern_not_active",
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM roster_assignments WHERE period_id = ?"
            " AND member_id = ? AND work_date = ?",
            (period_id, member_id, work_date.isoformat()),
        )
        if existing is not None:
            raise ConflictError(
                f"{member['name']} already has an assignment on {work_date.isoformat()}"
                f" in {period['reference']}; remove it before reassigning",
                code="roster_assignment_exists",
            )
        cursor = conn.execute(
            "INSERT INTO roster_assignments (period_id, member_id, pattern_id, work_date,"
            " kind, notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                period_id,
                member_id,
                pattern_id,
                work_date.isoformat(),
                "rest" if rest else "work",
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        assignment_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "roster.assign",
            "roster_period",
            period_id,
            {
                "member_id": member_id,
                "work_date": work_date.isoformat(),
                "kind": "rest" if rest else "work",
            },
        )
        row = fetch_one(conn, "SELECT * FROM roster_assignments WHERE id = ?", (assignment_id,))
        assert row is not None
        return row


def remove_assignment(db: Database, *, actor: str, assignment_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM roster_assignments WHERE id = ?", (assignment_id,))
        if row is None:
            raise NotFoundError(
                f"roster assignment {assignment_id} does not exist",
                code="roster_assignment_not_found",
            )
        _draft_period(conn, int(row["period_id"]), "be changed")
        conn.execute("DELETE FROM roster_assignments WHERE id = ?", (assignment_id,))
        db.audit(
            conn,
            actor,
            "roster.unassign",
            "roster_period",
            int(row["period_id"]),
            {"member_id": int(row["member_id"]), "work_date": row["work_date"]},
        )
        return {"removed_assignment_id": assignment_id, "work_date": row["work_date"]}


def apply_rotation(
    db: Database,
    *,
    actor: str,
    period_id: int,
    member_id: int,
    pattern_id: int,
    starts_on: date,
    work_days: int,
    rest_days: int,
    cycles: int = 1,
) -> Row:
    """Fill a member's days from a repeating work/rest cycle.

    Every generated day must fall inside the period and be
    unassigned; the whole rotation is one transaction, so a
    clash leaves nothing half-applied.
    """
    actor = require_actor(actor)
    if work_days < 1 or rest_days < 0 or cycles < 1:
        raise ValidationError(
            "a rotation needs work_days >= 1, rest_days >= 0 and cycles >= 1",
            code="roster_rotation_invalid",
        )
    plan: list[tuple[date, bool]] = []
    day = starts_on
    for _ in range(cycles):
        for _ in range(work_days):
            plan.append((day, False))
            day += timedelta(days=1)
        for _ in range(rest_days):
            plan.append((day, True))
            day += timedelta(days=1)
    with db.transaction() as conn:
        period = _draft_period(conn, period_id, "be assigned")
        member = member_row(conn, member_id)
        if not int(member["active"]):
            raise StateError(
                f"crew member {member['name']} is inactive and cannot be rostered",
                code="roster_member_inactive",
            )
        pattern = pattern_row(conn, pattern_id)
        require_status(
            pattern,
            ("active",),
            f"shift pattern {pattern['code']} is retired",
            code="shift_pattern_not_active",
        )
        for work_date, _rest in plan:
            _check_day(period, work_date)
        existing = {
            str(r["work_date"])
            for r in fetch_all(
                conn,
                "SELECT work_date FROM roster_assignments WHERE period_id = ? AND member_id = ?",
                (period_id, member_id),
            )
        }
        clashes = [d.isoformat() for d, _ in plan if d.isoformat() in existing]
        if clashes:
            raise ConflictError(
                f"{member['name']} already has assignments on {', '.join(clashes)};"
                " remove them before applying a rotation",
                code="roster_assignment_exists",
            )
        for work_date, is_rest in plan:
            conn.execute(
                "INSERT INTO roster_assignments (period_id, member_id, pattern_id,"
                " work_date, kind, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    period_id,
                    member_id,
                    None if is_rest else pattern_id,
                    work_date.isoformat(),
                    "rest" if is_rest else "work",
                    actor,
                    db.now_iso(),
                ),
            )
        db.audit(
            conn,
            actor,
            "roster.rotation",
            "roster_period",
            period_id,
            {
                "member_id": member_id,
                "pattern_code": pattern["code"],
                "work_days": work_days,
                "rest_days": rest_days,
                "cycles": cycles,
                "assignments": len(plan),
            },
        )
    return {
        "period_id": period_id,
        "member_id": member_id,
        "assignments_created": len(plan),
        "work_assignments": sum(1 for _, r in plan if not r),
        "rest_assignments": sum(1 for _, r in plan if r),
        "starts_on": plan[0][0].isoformat(),
        "ends_on": plan[-1][0].isoformat(),
    }


def archive_period(db: Database, *, actor: str, period_id: int, archived_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        period = period_row(conn, period_id)
        require_status(
            period,
            ("draft", "published"),
            f"roster period {period['reference']} is {period['status']}",
            code="roster_period_not_archivable",
        )
        conn.execute(
            "UPDATE roster_periods SET status = 'archived', archived_by = ?,"
            " archived_on = ? WHERE id = ?",
            (actor, archived_on.isoformat(), period_id),
        )
        db.audit(
            conn,
            actor,
            "roster.archive",
            "roster_period",
            period_id,
            {"reference": period["reference"]},
        )
        return period_row(conn, period_id)


def publish_period(db: Database, *, actor: str, period_id: int, published_on: date) -> Row:
    """Publish a draft period; segregated and rest-rule checked.

    The violation check lives in :mod:`standfast.roster_reports`
    and is imported here to keep the report queries with the
    other reports; the check and the publish share one
    transaction through the nested-join rule.
    """
    from standfast.roster_reports import validate_period

    actor = require_actor(actor)
    with db.transaction() as conn:
        period = _draft_period(conn, period_id, "be published")
        require_segregated(
            actor,
            period["created_by"],
            "the period creator cannot publish their own roster",
            code="roster_publish_segregation",
        )
        if int(period["assignment_count"]) == 0:
            raise StateError(
                f"roster period {period['reference']} has no assignments to publish",
                code="roster_period_empty",
            )
    report = validate_period(db, period_id)
    if report["violations"]:
        kinds = sorted({str(v["kind"]) for v in report["violations"]})
        raise StateError(
            f"roster period has {len(report['violations'])} rest-rule violation(s)"
            f" ({', '.join(kinds)}); fix them before publishing",
            code="roster_rest_violations",
        )
    with db.transaction() as conn:
        period = _draft_period(conn, period_id, "be published")
        conn.execute(
            "UPDATE roster_periods SET status = 'published', published_by = ?,"
            " published_on = ? WHERE id = ?",
            (actor, published_on.isoformat(), period_id),
        )
        db.audit(
            conn,
            actor,
            "roster.publish",
            "roster_period",
            period_id,
            {"reference": period["reference"]},
        )
        return period_row(conn, period_id)
