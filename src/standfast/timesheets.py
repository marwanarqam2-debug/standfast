"""Crew timesheets: one member, one Monday-starting week, exact costing.

Rules, stated once here and in docs/labour.md:

* A timesheet covers Monday to Sunday. A non-Monday week start is
  refused naming the Monday, never silently corrected.
* Worked kinds are ``standard``, ``travel`` and ``training`` (plus
  explicitly entered ``overtime``). The first
  ``labour.overtime_threshold_minutes`` worked minutes in a day
  (default 480) are paid at the member's hourly rate; beyond that
  that are auto-classified as ``overtime`` and paid at the member's
  overtime multiplier. An entry straddling the threshold is split
  into two rows so each row's kind and cost are exact.
* ``sick`` and ``holiday`` are paid at the standard rate, capped at
  480 minutes a day between them, and do not count toward the
  overtime threshold.
* Caps are refusals, not clamps: ``labour.daily_cap_minutes``
  (default 960) in a day and ``labour.weekly_cap_minutes``
  (default 3600) in the week.
* Every entry snapshots the member's rate and multiplier. A member
  with no recorded rate (0) cannot be costed, so entries are refused
  until a rate is set -- costing labour at zero would be a lie.
* An entry linked to a job must fall on the job's scheduled date and
  cannot exceed the job's diary duration for that member. Unlinked
  worked time on a day the member's crew had a job is allowed (yard
  work happens) but returned with a warning naming the job.
* Entries are editable only while the sheet is ``draft`` or
  ``rejected``; editing a rejected sheet returns it to ``draft``.
  Lifecycle (submit/approve/reject/pay) is in
  :mod:`standfast.timesheet_lifecycle`.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.settings import labour_limits
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_positive_int
from standfast.workforce import member_row

ENTRY_KINDS = ("standard", "overtime", "travel", "training", "sick", "holiday")
WORKED_KINDS = ("standard", "overtime", "travel", "training")
LEAVE_ENTRY_KINDS = ("sick", "holiday")
TIMESHEET_STATUSES = ("draft", "submitted", "approved", "rejected", "paid")
OVERTIME_THRESHOLD_MINUTES = 480
DAILY_CAP_MINUTES = 960
WEEKLY_CAP_MINUTES = 3600
LEAVE_DAY_CAP_MINUTES = 480


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def entry_cost_cents(minutes: int, rate_cents: int, kind: str, multiplier_bp: int) -> int:
    """Exact cost of one entry, rounded half up to whole cents."""
    if kind == "overtime":
        numerator = minutes * rate_cents * multiplier_bp
        denominator = 60 * 10_000
    else:
        numerator = minutes * rate_cents
        denominator = 60
    return (2 * numerator + denominator) // (2 * denominator)


def _timesheet_row(conn: sqlite3.Connection, timesheet_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT t.*, m.name AS member_name, m.role AS member_role,"
        " c.name AS crew_name FROM timesheets t"
        " JOIN crew_members m ON m.id = t.member_id"
        " JOIN crews c ON c.id = m.crew_id WHERE t.id = ?",
        (timesheet_id,),
    )
    if row is None:
        raise NotFoundError(f"timesheet {timesheet_id} does not exist", code="timesheet_not_found")
    row["entries"] = fetch_all(
        conn,
        "SELECT e.*, j.reference AS job_reference FROM timesheet_entries e"
        " LEFT JOIN jobs j ON j.id = e.job_id"
        " WHERE e.timesheet_id = ? ORDER BY e.entry_date, e.id",
        (timesheet_id,),
    )
    row["total_minutes"] = sum(int(e["minutes"]) for e in row["entries"])
    row["total_cost_cents"] = sum(int(e["cost_cents"]) for e in row["entries"])
    by_kind: dict[str, int] = {}
    for entry in row["entries"]:
        by_kind[str(entry["kind"])] = by_kind.get(str(entry["kind"]), 0) + int(entry["minutes"])
    row["minutes_by_kind"] = by_kind
    return row


def create_timesheet(db: Database, *, actor: str, member_id: int, week_start: date) -> Row:
    actor = require_actor(actor)
    if week_start.weekday() != 0:
        raise ValidationError(
            f"week start {week_start.isoformat()} is not a Monday;"
            f" the week containing it starts {monday_of(week_start).isoformat()}",
            code="timesheet_week_not_monday",
        )
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        if not member["active"]:
            raise ConflictError(
                f"crew member {member['name']!r} is inactive", code="member_inactive"
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM timesheets WHERE member_id = ? AND week_start = ?",
            (member_id, week_start.isoformat()),
        )
        if existing is not None:
            raise ConflictError(
                f"{member['name']} already has timesheet {existing['id']}"
                f" for week {week_start.isoformat()}",
                code="timesheet_exists",
            )
        cursor = conn.execute(
            "INSERT INTO timesheets (member_id, week_start, created_by, created_at)"
            " VALUES (?, ?, ?, ?)",
            (member_id, week_start.isoformat(), actor, db.now_iso()),
        )
        timesheet_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="timesheet.create",
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={"member": member["name"], "week_start": week_start.isoformat()},
        )
        return _timesheet_row(conn, timesheet_id)


def get_timesheet(db: Database, timesheet_id: int) -> Row:
    with db.read() as conn:
        return _timesheet_row(conn, timesheet_id)


def list_timesheets(
    db: Database,
    *,
    member_id: int | None = None,
    week_start: date | None = None,
    status: str | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, TIMESHEET_STATUSES, field="timesheet status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.id FROM timesheets t"
            " WHERE (? IS NULL OR t.member_id = ?)"
            " AND (? IS NULL OR t.week_start = ?)"
            " AND (? IS NULL OR t.status = ?)"
            " ORDER BY t.week_start, t.member_id",
            (
                member_id,
                member_id,
                week_start.isoformat() if week_start else None,
                week_start.isoformat() if week_start else None,
                status,
                status,
            ),
        )
        return [_timesheet_row(conn, int(row["id"])) for row in rows]


def _require_editable(sheet: Row) -> None:
    if sheet["status"] not in ("draft", "rejected"):
        raise StateError(
            f"timesheet {sheet['id']} is {sheet['status']}; entries can only"
            " change while draft or rejected",
            code="timesheet_not_editable",
        )


def _job_warnings(
    conn: sqlite3.Connection, member: Row, entry_date: date, job_id: int | None
) -> list[str]:
    if job_id is not None:
        return []
    jobs = fetch_all(
        conn,
        "SELECT reference FROM jobs WHERE crew_id = ? AND scheduled_date = ?"
        " AND status IN ('scheduled', 'in_progress', 'completed')"
        " ORDER BY start_time, id",
        (member["crew_id"], entry_date.isoformat()),
    )
    return [
        f"unlinked worked time on {entry_date.isoformat()} while crew"
        f" {member['crew_name']!r} had job {job['reference']}"
        for job in jobs
    ]


def add_entry(
    db: Database,
    *,
    actor: str,
    timesheet_id: int,
    entry_date: date,
    minutes: int,
    kind: str = "standard",
    job_id: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, ENTRY_KINDS, field="entry kind")
    require_positive_int(minutes, field="minutes")
    clean_notes = optional_text(notes, field="notes")
    with db.transaction() as conn:
        sheet = _timesheet_row(conn, timesheet_id)
        _require_editable(sheet)
        member = member_row(conn, int(sheet["member_id"]))
        week_start = date.fromisoformat(str(sheet["week_start"]))
        if not week_start <= entry_date <= week_start + timedelta(days=6):
            raise ValidationError(
                f"entry date {entry_date.isoformat()} is outside the timesheet"
                f" week {week_start.isoformat()} to"
                f" {(week_start + timedelta(days=6)).isoformat()}",
                code="timesheet_entry_outside_week",
            )
        rate = int(member["hourly_rate_cents"])
        if rate == 0:
            raise ConflictError(
                f"crew member {member['name']!r} has no hourly rate recorded;"
                " set one before costing time",
                code="member_rate_not_recorded",
            )
        multiplier = int(member["overtime_multiplier_bp"])
        if job_id is not None:
            job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
            if job is None:
                raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
            if job["scheduled_date"] != entry_date.isoformat():
                raise ValidationError(
                    f"job {job['reference']} is scheduled {job['scheduled_date']},"
                    f" not {entry_date.isoformat()}",
                    code="timesheet_job_date_mismatch",
                )
            start_h, start_m = (int(part) for part in str(job["start_time"]).split(":"))
            end_h, end_m = (int(part) for part in str(job["end_time"]).split(":"))
            duration = (end_h * 60 + end_m) - (start_h * 60 + start_m)
            already = fetch_one(
                conn,
                "SELECT COALESCE(SUM(minutes), 0) AS total FROM timesheet_entries"
                " WHERE timesheet_id = ? AND job_id = ?",
                (timesheet_id, job_id),
            )
            booked = int(already["total"]) if already is not None else 0
            if booked + minutes > duration:
                raise ConflictError(
                    f"job {job['reference']} runs {duration} minutes;"
                    f" {booked} already recorded for {member['name']},"
                    f" cannot add {minutes}",
                    code="timesheet_job_minutes_exceeded",
                )
        limits = labour_limits(conn)
        day_rows = fetch_all(
            conn,
            "SELECT kind, SUM(minutes) AS total FROM timesheet_entries"
            " WHERE timesheet_id = ? AND entry_date = ? GROUP BY kind",
            (timesheet_id, entry_date.isoformat()),
        )
        day_total = sum(int(row["total"]) for row in day_rows)
        if day_total + minutes > int(limits["daily_cap_minutes"]):
            raise ConflictError(
                f"{entry_date.isoformat()} already records {day_total} minutes;"
                f" adding {minutes} exceeds the {limits['daily_cap_minutes']}-minute day cap",
                code="timesheet_daily_cap_exceeded",
            )
        if int(sheet["total_minutes"]) + minutes > int(limits["weekly_cap_minutes"]):
            raise ConflictError(
                f"week already records {sheet['total_minutes']} minutes;"
                f" adding {minutes} exceeds the {limits['weekly_cap_minutes']}-minute week cap",
                code="timesheet_weekly_cap_exceeded",
            )
        parts: list[tuple[str, int]] = []
        if clean_kind in LEAVE_ENTRY_KINDS:
            leave_before = sum(
                int(row["total"]) for row in day_rows if row["kind"] in LEAVE_ENTRY_KINDS
            )
            if leave_before + minutes > LEAVE_DAY_CAP_MINUTES:
                raise ConflictError(
                    f"sick/holiday on {entry_date.isoformat()} already totals"
                    f" {leave_before} minutes; cap is {LEAVE_DAY_CAP_MINUTES}",
                    code="timesheet_leave_cap_exceeded",
                )
            parts = [(clean_kind, minutes)]
        elif clean_kind == "overtime":
            parts = [("overtime", minutes)]
        else:
            worked_before = sum(
                int(row["total"]) for row in day_rows if row["kind"] in WORKED_KINDS
            )
            standard_part = max(
                0, min(minutes, int(limits["overtime_threshold_minutes"]) - worked_before)
            )
            if standard_part:
                parts.append((clean_kind, standard_part))
            if minutes - standard_part:
                parts.append(("overtime", minutes - standard_part))
        for part_kind, part_minutes in parts:
            conn.execute(
                "INSERT INTO timesheet_entries (timesheet_id, entry_date, job_id,"
                " minutes, kind, rate_cents_snapshot,"
                " overtime_multiplier_bp_snapshot, cost_cents, notes, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    timesheet_id,
                    entry_date.isoformat(),
                    job_id,
                    part_minutes,
                    part_kind,
                    rate,
                    multiplier,
                    entry_cost_cents(part_minutes, rate, part_kind, multiplier),
                    clean_notes,
                    db.now_iso(),
                ),
            )
        if sheet["status"] == "rejected":
            conn.execute(
                "UPDATE timesheets SET status = 'draft', rejected_by = NULL,"
                " rejected_at = NULL, rejection_reason = NULL WHERE id = ?",
                (timesheet_id,),
            )
        db.audit(
            conn,
            actor=actor,
            action="timesheet.entry_add",
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={
                "member": member["name"],
                "date": entry_date.isoformat(),
                "kind": clean_kind,
                "minutes": minutes,
                "parts": [{"kind": k, "minutes": m} for k, m in parts],
                "job_id": job_id,
            },
        )
        result = _timesheet_row(conn, timesheet_id)
        result["warnings"] = (
            _job_warnings(conn, member, entry_date, job_id) if clean_kind in WORKED_KINDS else []
        )
        return result


def remove_entry(db: Database, *, actor: str, timesheet_id: int, entry_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        sheet = _timesheet_row(conn, timesheet_id)
        _require_editable(sheet)
        entry = fetch_one(
            conn,
            "SELECT * FROM timesheet_entries WHERE id = ? AND timesheet_id = ?",
            (entry_id, timesheet_id),
        )
        if entry is None:
            raise NotFoundError(
                f"entry {entry_id} does not exist on timesheet {timesheet_id}",
                code="timesheet_entry_not_found",
            )
        conn.execute("DELETE FROM timesheet_entries WHERE id = ?", (entry_id,))
        db.audit(
            conn,
            actor=actor,
            action="timesheet.entry_remove",
            entity_type="timesheet",
            entity_id=timesheet_id,
            detail={
                "entry_id": entry_id,
                "date": entry["entry_date"],
                "kind": entry["kind"],
                "minutes": entry["minutes"],
            },
        )
        return _timesheet_row(conn, timesheet_id)
