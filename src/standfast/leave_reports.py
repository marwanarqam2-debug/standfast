"""Leave reporting: availability calendar and leave balances.

Read models over leave records and exceptions; the mutations and
the diary-blocking check live in :mod:`standfast.leave`.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import NotFoundError, ValidationError
from standfast.leave import crew_unavailability
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.timesheets import monday_of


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
