"""Leave records and availability exceptions: when a member cannot go out.

Approved leave blocks the whole day range; a partial-day exception
(dentist at 10:00) blocks only overlapping diary windows, and an
exception with no times blocks the whole day. The diary check in
:mod:`standfast.job_checks` and the planner in
:mod:`standfast.planner` share :func:`crew_unavailability`, so a crew
is never promised on a day one of its members is away. Jobs already
in the diary when leave is approved are grandfathered -- approval
reports the clash instead of silently cancelling work.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.timesheets import monday_of
from standfast.validate import (
    optional_text,
    parse_time,
    require_actor,
    require_choice,
    require_text,
    require_time_range,
)
from standfast.workforce import member_row

LEAVE_KINDS = ("holiday", "sick", "training", "unpaid", "other")
LEAVE_STATUSES = ("pending", "approved", "rejected", "cancelled")

_LEAVE_SELECT = (
    "SELECT l.*, m.name AS member_name, c.name AS crew_name FROM leave_records l"
    " JOIN crew_members m ON m.id = l.member_id"
    " JOIN crews c ON c.id = m.crew_id"
)


def _leave_row(conn: sqlite3.Connection, leave_id: int) -> Row:
    row = fetch_one(conn, _LEAVE_SELECT + " WHERE l.id = ?", (leave_id,))
    if row is None:
        raise NotFoundError(f"leave record {leave_id} does not exist", code="leave_not_found")
    return row


def request_leave(
    db: Database,
    *,
    actor: str,
    member_id: int,
    kind: str,
    starts_on: date,
    ends_on: date,
    reason: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, LEAVE_KINDS, field="leave kind")
    if ends_on < starts_on:
        raise ValidationError(
            f"leave ends {ends_on.isoformat()} before it starts {starts_on.isoformat()}",
            code="leave_range_invalid",
        )
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        clash = fetch_one(
            conn,
            "SELECT id, kind, starts_on, ends_on, status FROM leave_records"
            " WHERE member_id = ? AND status IN ('pending', 'approved')"
            " AND starts_on <= ? AND ? <= ends_on ORDER BY starts_on, id",
            (member_id, ends_on.isoformat(), starts_on.isoformat()),
        )
        if clash is not None:
            raise ConflictError(
                f"{member['name']} already has {clash['status']} {clash['kind']}"
                f" leave {clash['starts_on']} to {clash['ends_on']}"
                f" (record {clash['id']}) overlapping this request",
                code="leave_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO leave_records (member_id, kind, starts_on, ends_on, reason,"
            " requested_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                clean_kind,
                starts_on.isoformat(),
                ends_on.isoformat(),
                optional_text(reason, field="reason"),
                actor,
                db.now_iso(),
            ),
        )
        leave_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="leave.request",
            entity_type="leave_record",
            entity_id=leave_id,
            detail={
                "member": member["name"],
                "kind": clean_kind,
                "starts_on": starts_on.isoformat(),
                "ends_on": ends_on.isoformat(),
            },
        )
        return _leave_row(conn, leave_id)


def _diary_clashes(conn: sqlite3.Connection, leave: Row) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT j.reference, j.scheduled_date FROM jobs j"
        " JOIN crew_members m ON m.crew_id = j.crew_id"
        " WHERE m.id = ? AND j.status IN ('scheduled', 'in_progress')"
        " AND j.scheduled_date BETWEEN ? AND ?"
        " ORDER BY j.scheduled_date, j.id",
        (leave["member_id"], leave["starts_on"], leave["ends_on"]),
    )


def decide_leave(
    db: Database, *, actor: str, leave_id: int, approve: bool, reason: str | None = None
) -> Row:
    actor = require_actor(actor)
    clean_reason = (
        require_text(reason or "", field="decision reason")
        if not approve
        else optional_text(reason, field="decision reason")
    )
    with db.transaction() as conn:
        leave = _leave_row(conn, leave_id)
        if leave["status"] != "pending":
            raise StateError(
                f"leave record {leave_id} is {leave['status']}; only pending"
                " requests can be decided",
                code="leave_transition_invalid",
            )
        if actor == leave["requested_by"]:
            raise ConflictError(
                f"{actor} requested leave {leave_id} and cannot decide it; segregation of duties",
                code="leave_segregation",
            )
        status = "approved" if approve else "rejected"
        conn.execute(
            "UPDATE leave_records SET status = ?, decided_by = ?, decided_at = ?,"
            " decision_reason = ? WHERE id = ?",
            (status, actor, db.now_iso(), clean_reason, leave_id),
        )
        db.audit(
            conn,
            actor=actor,
            action=f"leave.{status}",
            entity_type="leave_record",
            entity_id=leave_id,
            detail={
                "member": leave["member_name"],
                "kind": leave["kind"],
                "starts_on": leave["starts_on"],
                "ends_on": leave["ends_on"],
                "reason": clean_reason,
            },
        )
        result = _leave_row(conn, leave_id)
        result["diary_clashes"] = _diary_clashes(conn, leave) if approve else []
        return result


def cancel_leave(db: Database, *, actor: str, leave_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancellation reason")
    with db.transaction() as conn:
        leave = _leave_row(conn, leave_id)
        if leave["status"] not in ("pending", "approved"):
            raise StateError(
                f"leave record {leave_id} is {leave['status']} and cannot be cancelled",
                code="leave_transition_invalid",
            )
        conn.execute(
            "UPDATE leave_records SET status = 'cancelled', decision_reason = ? WHERE id = ?",
            (clean_reason, leave_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="leave.cancelled",
            entity_type="leave_record",
            entity_id=leave_id,
            detail={"member": leave["member_name"], "reason": clean_reason},
        )
        return _leave_row(conn, leave_id)


def list_leave(
    db: Database,
    *,
    member_id: int | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, LEAVE_STATUSES, field="leave status")
    with db.read() as conn:
        return fetch_all(
            conn,
            _LEAVE_SELECT + " WHERE (? IS NULL OR l.member_id = ?)"
            " AND (? IS NULL OR l.status = ?)"
            " AND (? IS NULL OR l.ends_on >= ?)"
            " AND (? IS NULL OR l.starts_on <= ?)"
            " ORDER BY l.starts_on, l.id",
            (
                member_id,
                member_id,
                status,
                status,
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )


def add_exception(
    db: Database,
    *,
    actor: str,
    member_id: int,
    exception_date: date,
    reason: str,
    start_time: str | None = None,
    end_time: str | None = None,
) -> Row:
    """Mark a member unavailable for a day, or part of it."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="exception reason")
    if (start_time is None) != (end_time is None):
        raise ValidationError(
            "an availability exception needs both start and end times, or neither",
            code="availability_window_incomplete",
        )
    clean_start = parse_time(start_time, field="start time") if start_time else None
    clean_end = parse_time(end_time, field="end time") if end_time else None
    if clean_start is not None and clean_end is not None:
        require_time_range(clean_start, clean_end)
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        # Overlap, not just exact duplicates: an all-day exception
        # overlaps everything that day, and timed windows overlap
        # when they intersect (back-to-back is fine).
        duplicate = fetch_one(
            conn,
            "SELECT id, start_time, end_time FROM availability_exceptions"
            " WHERE member_id = ? AND exception_date = ?"
            " AND (start_time IS NULL OR ? IS NULL"
            "      OR (start_time < ? AND ? < end_time))"
            " ORDER BY id LIMIT 1",
            (
                member_id,
                exception_date.isoformat(),
                clean_start,
                clean_end,
                clean_start,
            ),
        )
        if duplicate is not None:
            window = (
                "all day"
                if duplicate["start_time"] is None
                else f"{duplicate['start_time']}-{duplicate['end_time']}"
            )
            raise ConflictError(
                f"{member['name']} already has an exception on"
                f" {exception_date.isoformat()} ({window},"
                f" record {duplicate['id']}) overlapping this one",
                code="availability_exception_exists",
            )
        cursor = conn.execute(
            "INSERT INTO availability_exceptions (member_id, exception_date,"
            " start_time, end_time, reason, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                exception_date.isoformat(),
                clean_start,
                clean_end,
                clean_reason,
                actor,
                db.now_iso(),
            ),
        )
        exception_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="availability.exception_add",
            entity_type="crew_member",
            entity_id=member_id,
            detail={
                "member": member["name"],
                "date": exception_date.isoformat(),
                "start_time": clean_start,
                "end_time": clean_end,
                "reason": clean_reason,
            },
        )
        row = fetch_one(
            conn,
            "SELECT e.*, m.name AS member_name FROM availability_exceptions e"
            " JOIN crew_members m ON m.id = e.member_id WHERE e.id = ?",
            (exception_id,),
        )
        assert row is not None
        return row


def remove_exception(db: Database, *, actor: str, exception_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = fetch_one(
            conn,
            "SELECT e.*, m.name AS member_name FROM availability_exceptions e"
            " JOIN crew_members m ON m.id = e.member_id WHERE e.id = ?",
            (exception_id,),
        )
        if row is None:
            raise NotFoundError(
                f"availability exception {exception_id} does not exist",
                code="availability_exception_not_found",
            )
        conn.execute("DELETE FROM availability_exceptions WHERE id = ?", (exception_id,))
        db.audit(
            conn,
            actor=actor,
            action="availability.exception_remove",
            entity_type="crew_member",
            entity_id=int(row["member_id"]),
            detail={"member": row["member_name"], "date": row["exception_date"]},
        )
        return row


def list_exceptions(
    db: Database, *, member_id: int | None = None, date_from: date | None = None
) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT e.*, m.name AS member_name, c.name AS crew_name"
            " FROM availability_exceptions e"
            " JOIN crew_members m ON m.id = e.member_id"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE (? IS NULL OR e.member_id = ?)"
            " AND (? IS NULL OR e.exception_date >= ?)"
            " ORDER BY e.exception_date, m.name, e.id",
            (
                member_id,
                member_id,
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
            ),
        )


def crew_unavailability(
    conn: sqlite3.Connection,
    crew_id: int,
    on_date: date,
    start_time: str | None = None,
    end_time: str | None = None,
) -> list[Row]:
    """Members of a crew unavailable on a date (optionally a window).

    Approved leave blocks the day; exceptions block the day or the
    overlapping part of it. Returns one row per block with the
    member and the reason, for named conflict messages.
    """
    rows: list[Row] = []
    for leave in fetch_all(
        conn,
        "SELECT m.id AS member_id, m.name AS member_name, l.kind, l.starts_on,"
        " l.ends_on FROM leave_records l"
        " JOIN crew_members m ON m.id = l.member_id"
        " WHERE m.crew_id = ? AND m.active = 1 AND l.status = 'approved'"
        " AND l.starts_on <= ? AND ? <= l.ends_on ORDER BY m.name",
        (crew_id, on_date.isoformat(), on_date.isoformat()),
    ):
        rows.append(
            {
                "member_id": leave["member_id"],
                "member_name": leave["member_name"],
                "reason": (
                    f"on approved {leave['kind']} leave {leave['starts_on']} to {leave['ends_on']}"
                ),
                "source": "leave",
            }
        )
    for exception in fetch_all(
        conn,
        "SELECT m.id AS member_id, m.name AS member_name, e.start_time,"
        " e.end_time, e.reason FROM availability_exceptions e"
        " JOIN crew_members m ON m.id = e.member_id"
        " WHERE m.crew_id = ? AND m.active = 1 AND e.exception_date = ?"
        " ORDER BY m.name, e.id",
        (crew_id, on_date.isoformat()),
    ):
        if exception["start_time"] is not None and start_time is not None and end_time is not None:
            if not (
                str(exception["start_time"]) < end_time and start_time < str(exception["end_time"])
            ):
                continue
            window = f" {exception['start_time']}-{exception['end_time']}"
        elif exception["start_time"] is not None:
            window = f" {exception['start_time']}-{exception['end_time']}"
        else:
            window = " all day"
        rows.append(
            {
                "member_id": exception["member_id"],
                "member_name": exception["member_name"],
                "reason": f"unavailable{window}: {exception['reason']}",
                "source": "exception",
            }
        )
    return rows


def availability_calendar(db: Database, *, crew_id: int, week_start: date) -> Row:
    """One crew's week: per day, who is away and what is booked."""
    if week_start != monday_of(week_start):
        raise ValidationError(
            f"week start {week_start.isoformat()} is not a Monday;"
            f" the week containing it starts {monday_of(week_start).isoformat()}",
            code="timesheet_week_not_monday",
        )
    with db.read() as conn:
        crew = fetch_one(conn, "SELECT * FROM crews WHERE id = ?", (crew_id,))
        if crew is None:
            raise NotFoundError(f"crew {crew_id} does not exist", code="crew_not_found")
        members = fetch_all(
            conn,
            "SELECT id, name, role FROM crew_members"
            " WHERE crew_id = ? AND active = 1 ORDER BY name",
            (crew_id,),
        )
        days: list[Row] = []
        for offset in range(7):
            day = week_start + timedelta(days=offset)
            away = crew_unavailability(conn, crew_id, day)
            jobs = fetch_all(
                conn,
                "SELECT reference, kind, start_time, end_time, status FROM jobs"
                " WHERE crew_id = ? AND scheduled_date = ?"
                " AND status IN ('scheduled', 'in_progress', 'completed')"
                " ORDER BY start_time, id",
                (crew_id, day.isoformat()),
            )
            days.append(
                {
                    "date": day.isoformat(),
                    "weekday": day.strftime("%A"),
                    "unavailable": away,
                    "available_member_count": len(members)
                    - len({int(row["member_id"]) for row in away}),
                    "member_count": len(members),
                    "jobs": jobs,
                }
            )
    return {
        "crew_id": crew_id,
        "crew_name": crew["name"],
        "week_start": week_start.isoformat(),
        "members": members,
        "days": days,
    }


def leave_balance_report(db: Database, *, year: int) -> list[Row]:
    """Approved leave days per member and kind within a calendar year.

    Days are counted inclusively and clipped to the year, so leave
    spanning New Year contributes its days to each year correctly.
    Pending requests are reported separately, never as taken.
    """
    if not 1900 <= year <= 9999:
        raise ValidationError(f"year {year} is not a calendar year", code="year_invalid")
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT l.member_id, m.name AS member_name, c.name AS crew_name,"
            " l.kind, l.status, l.starts_on, l.ends_on FROM leave_records l"
            " JOIN crew_members m ON m.id = l.member_id"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE l.status IN ('approved', 'pending')"
            " AND l.starts_on <= ? AND ? <= l.ends_on"
            " ORDER BY c.name, m.name, l.kind",
            (year_end.isoformat(), year_start.isoformat()),
        )
    by_member: dict[int, Row] = {}
    for row in rows:
        starts = max(year_start, date.fromisoformat(str(row["starts_on"])))
        ends = min(year_end, date.fromisoformat(str(row["ends_on"])))
        days = (ends - starts).days + 1
        entry = by_member.setdefault(
            int(row["member_id"]),
            {
                "member_id": row["member_id"],
                "member_name": row["member_name"],
                "crew_name": row["crew_name"],
                "year": year,
                "approved_days_by_kind": {},
                "approved_days": 0,
                "pending_days": 0,
            },
        )
        if row["status"] == "approved":
            kinds = entry["approved_days_by_kind"]
            kinds[str(row["kind"])] = kinds.get(str(row["kind"]), 0) + days
            entry["approved_days"] = int(entry["approved_days"]) + days
        else:
            entry["pending_days"] = int(entry["pending_days"]) + days
    return sorted(
        by_member.values(),
        key=lambda row: (str(row["crew_name"]), str(row["member_name"])),
    )
