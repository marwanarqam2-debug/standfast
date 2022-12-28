"""Scheduling planner: earliest slot and crew suggestion, with reasons.

The planner writes nothing. It replays the same checks scheduling
itself uses -- diary overlaps, delivery promises, certification
eligibility, approved leave and availability exceptions, safety-
critical vehicle maintenance -- over candidate windows, and reports
the earliest window that passes, or every distinct blocker that
stopped the window search. Candidate starts step every 30 minutes
inside the working day bounds (default 07:00-17:00).
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.eligibility import crew_eligibility_on
from standfast.errors import StandfastError, ValidationError
from standfast.job_checks import check_crew_vehicle, check_diary_conflicts
from standfast.jobs import JOB_KINDS
from standfast.leave import crew_unavailability
from standfast.store import Database, Row, fetch_all
from standfast.timesheets import monday_of
from standfast.validate import parse_time, require_choice, require_positive_int, require_time_range

SLOT_STEP_MINUTES = 30
MAX_WINDOW_DAYS = 62


def _minutes(time_text: str) -> int:
    hours, minutes = (int(part) for part in time_text.split(":"))
    return hours * 60 + minutes


def _time_text(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _crew_week_minutes(conn: sqlite3.Connection, crew_id: int, on_date: date) -> int:
    monday = monday_of(on_date)
    rows = fetch_all(
        conn,
        "SELECT start_time, end_time FROM jobs WHERE crew_id = ?"
        " AND scheduled_date BETWEEN ? AND ?"
        " AND status IN ('scheduled', 'in_progress', 'completed')",
        (crew_id, monday.isoformat(), (monday + timedelta(days=6)).isoformat()),
    )
    return sum(_minutes(str(row["end_time"])) - _minutes(str(row["start_time"])) for row in rows)


def _suggest_on(
    conn: sqlite3.Connection,
    *,
    kind: str,
    on_date: date,
    start_time: str,
    end_time: str,
    min_members: int,
) -> Row:
    crews = fetch_all(
        conn,
        "SELECT c.id, c.name, COUNT(m.id) AS member_count FROM crews c"
        " LEFT JOIN crew_members m ON m.crew_id = c.id AND m.active = 1"
        " WHERE c.status = 'active' GROUP BY c.id ORDER BY c.name",
    )
    suggested: list[Row] = []
    rejected: list[Row] = []
    for crew in crews:
        crew_id = int(crew["id"])
        reasons: list[str] = []
        if int(crew["member_count"]) < min_members:
            reasons.append(f"only {crew['member_count']} active member(s), needs {min_members}")
        eligibility = crew_eligibility_on(conn, crew_id, kind, on_date)
        for gap in eligibility["gaps"]:
            reasons.append(
                f"{gap['member_name']} ({gap['role']}) lacks {gap['type_code']}"
                f" ({str(gap['reason']).replace('_', ' ')})"
            )
        for away in crew_unavailability(conn, crew_id, on_date, start_time, end_time):
            reasons.append(f"{away['member_name']} {away['reason']}")
        try:
            check_diary_conflicts(
                conn,
                scheduled_date=on_date,
                start_time=start_time,
                end_time=end_time,
                crew_id=crew_id,
                vehicle_id=None,
            )
        except StandfastError as error:
            reasons.append(str(error))
        entry: Row = {
            "crew_id": crew_id,
            "crew_name": crew["name"],
            "member_count": int(crew["member_count"]),
            "week_booked_minutes": _crew_week_minutes(conn, crew_id, on_date),
        }
        if reasons:
            entry["reasons"] = reasons
            rejected.append(entry)
        else:
            suggested.append(entry)
    suggested.sort(key=lambda row: (int(row["week_booked_minutes"]), str(row["crew_name"])))
    return {
        "kind": kind,
        "date": on_date.isoformat(),
        "start_time": start_time,
        "end_time": end_time,
        "min_members": min_members,
        "suggested": suggested,
        "rejected": rejected,
    }


def suggest_crews(
    db: Database,
    *,
    kind: str,
    on_date: date,
    start_time: str,
    end_time: str,
    min_members: int = 1,
) -> Row:
    """Crews that could take this job then, least booked this week first.

    A crew is suggested only if it is active, big enough, every
    member is certification-eligible for the kind on the date, nobody
    is on approved leave or under an overlapping exception, and the
    diary window is free. Rejected crews carry every reason.
    """
    clean_kind = require_choice(kind, JOB_KINDS, field="job kind")
    clean_start = parse_time(start_time, field="start time")
    clean_end = parse_time(end_time, field="end time")
    require_time_range(clean_start, clean_end)
    require_positive_int(min_members, field="minimum members")
    with db.read() as conn:
        return _suggest_on(
            conn,
            kind=clean_kind,
            on_date=on_date,
            start_time=clean_start,
            end_time=clean_end,
            min_members=min_members,
        )


def _candidate_blockers(
    conn: sqlite3.Connection,
    *,
    kind: str,
    on_date: date,
    start_time: str,
    end_time: str,
    crew_id: int | None,
    crew_size: int,
    vehicle_id: int | None,
) -> tuple[list[str], list[Row]]:
    blockers: list[str] = []
    suggested: list[Row] = []
    try:
        check_crew_vehicle(conn, crew_id, vehicle_id, on_date, kind, start_time, end_time)
    except StandfastError as error:
        blockers.append(str(error))
    try:
        check_diary_conflicts(
            conn,
            scheduled_date=on_date,
            start_time=start_time,
            end_time=end_time,
            crew_id=crew_id,
            vehicle_id=vehicle_id,
        )
    except StandfastError as error:
        blockers.append(str(error))
    if vehicle_id is not None:
        try:
            check_delivery_conflicts(
                conn,
                scheduled_date=on_date,
                window_start=start_time,
                window_end=end_time,
                vehicle_id=vehicle_id,
                driver_member_id=None,
            )
        except StandfastError as error:
            blockers.append(str(error))
    if crew_id is None:
        suggestion = _suggest_on(
            conn,
            kind=kind,
            on_date=on_date,
            start_time=start_time,
            end_time=end_time,
            min_members=crew_size,
        )
        suggested = suggestion["suggested"]
        if not suggested:
            reasons = sorted(
                {reason for crew in suggestion["rejected"] for reason in crew["reasons"]}
            )
            blockers.append(
                "no crew available: " + ("; ".join(reasons) if reasons else "no crews exist")
            )
    return blockers, suggested


def find_slot(
    db: Database,
    *,
    kind: str,
    duration_minutes: int,
    window_from: date,
    window_to: date,
    crew_id: int | None = None,
    crew_size: int = 1,
    vehicle_id: int | None = None,
    day_start: str = "07:00",
    day_end: str = "17:00",
) -> Row:
    """Earliest workable window in the search range, or why none works.

    With ``crew_id`` that crew must pass every check; without it, at
    least one crew of ``crew_size`` must be suggestible and the best
    (least booked) crews are returned with the slot.
    """
    clean_kind = require_choice(kind, JOB_KINDS, field="job kind")
    require_positive_int(duration_minutes, field="duration")
    require_positive_int(crew_size, field="crew size")
    if duration_minutes > 720:
        raise ValidationError(
            f"duration {duration_minutes} minutes exceeds a 720-minute working day",
            code="planner_duration_invalid",
        )
    if window_to < window_from:
        raise ValidationError(
            f"window ends {window_to.isoformat()} before it starts {window_from.isoformat()}",
            code="date_range_invalid",
        )
    if (window_to - window_from).days + 1 > MAX_WINDOW_DAYS:
        raise ValidationError(
            f"search window exceeds {MAX_WINDOW_DAYS} days", code="planner_window_too_wide"
        )
    clean_day_start = parse_time(day_start, field="day start")
    clean_day_end = parse_time(day_end, field="day end")
    require_time_range(clean_day_start, clean_day_end)
    if _minutes(clean_day_end) - _minutes(clean_day_start) < duration_minutes:
        raise ValidationError(
            f"a {duration_minutes}-minute job does not fit the"
            f" {clean_day_start}-{clean_day_end} working day",
            code="planner_duration_invalid",
        )
    blockers_by_date: list[Row] = []
    with db.read() as conn:
        day = window_from
        while day <= window_to:
            day_blockers: list[str] = []
            start = _minutes(clean_day_start)
            last_start = _minutes(clean_day_end) - duration_minutes
            while start <= last_start:
                start_text = _time_text(start)
                end_text = _time_text(start + duration_minutes)
                blockers, suggested = _candidate_blockers(
                    conn,
                    kind=clean_kind,
                    on_date=day,
                    start_time=start_text,
                    end_time=end_text,
                    crew_id=crew_id,
                    crew_size=crew_size,
                    vehicle_id=vehicle_id,
                )
                if not blockers:
                    return {
                        "found": True,
                        "kind": clean_kind,
                        "duration_minutes": duration_minutes,
                        "date": day.isoformat(),
                        "start_time": start_text,
                        "end_time": end_text,
                        "crew_id": crew_id,
                        "vehicle_id": vehicle_id,
                        "suggested_crews": suggested,
                        "blocked_days": blockers_by_date,
                    }
                for blocker in blockers:
                    if blocker not in day_blockers:
                        day_blockers.append(blocker)
                start += SLOT_STEP_MINUTES
            blockers_by_date.append({"date": day.isoformat(), "blockers": day_blockers})
            day += timedelta(days=1)
    return {
        "found": False,
        "kind": clean_kind,
        "duration_minutes": duration_minutes,
        "window_from": window_from.isoformat(),
        "window_to": window_to.isoformat(),
        "crew_id": crew_id,
        "vehicle_id": vehicle_id,
        "blocked_days": blockers_by_date,
    }
