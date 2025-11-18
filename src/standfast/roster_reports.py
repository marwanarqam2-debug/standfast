"""Roster validation, job conflicts and fairness.

Rest rules come from settings (``roster.max_consecutive_days``,
``roster.min_rest_days_per_week``) plus the labour weekly cap,
read inside the validation transaction so the numbers in the
report are the numbers that were checked. Only stated
assignments count: a day with no assignment is neither work
nor rest, and breaks a consecutive run -- gaps are reported
separately as unassigned days for members in the period.

Fairness uses exact fractions: each member's share of total
rostered minutes in basis points, and deviation from the mean
in basis points, rounded half up from the exact value.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.money import round_half_up
from standfast.roster import period_row
from standfast.roster_validation import member_days, validate_assignments
from standfast.settings import setting_values
from standfast.store import Database, Row, fetch_all

_member_days = member_days


def validate_period(db: Database, period_id: int) -> Row:
    with db.transaction() as conn:
        period = period_row(conn, period_id)
        rules = setting_values(
            conn,
            (
                "roster.max_consecutive_days",
                "roster.min_rest_days_per_week",
                "labour.weekly_cap_minutes",
            ),
        )
    return validate_assignments(period, rules)


def roster_conflicts(db: Database, period_id: int) -> Row:
    """Roster versus jobs and approved leave for the period.

    Jobs attach to crews, so a job conflicts for every rostered
    member of that crew: on a rest day, outside the shift hours,
    or (published periods only) on a day the member has no
    assignment at all. Approved leave overlapping a work
    assignment is a conflict in any status.
    """
    with db.read() as conn:
        period = period_row(conn, period_id)
        jobs = fetch_all(
            conn,
            "SELECT j.*, c.name AS crew_name FROM jobs j"
            " JOIN crews c ON c.id = j.crew_id"
            " WHERE j.status IN ('scheduled', 'in_progress')"
            " AND j.scheduled_date BETWEEN ? AND ? ORDER BY j.scheduled_date, j.id",
            (period["starts_on"], period["ends_on"]),
        )
        leave = fetch_all(
            conn,
            "SELECT l.*, m.name AS member_name FROM leave_records l"
            " JOIN crew_members m ON m.id = l.member_id"
            " WHERE l.status = 'approved' AND l.starts_on <= ? AND l.ends_on >= ?"
            " ORDER BY l.starts_on, l.id",
            (period["ends_on"], period["starts_on"]),
        )
        members = fetch_all(
            conn,
            "SELECT id, crew_id, name FROM crew_members WHERE active = 1 ORDER BY id",
        )
    by_member = _member_days(period["assignments"])
    crew_members: dict[int, list[Row]] = {}
    for member in members:
        crew_members.setdefault(int(member["crew_id"]), []).append(member)
    conflicts: list[Row] = []
    for job in jobs:
        for member in crew_members.get(int(job["crew_id"]), []):
            member_id = int(member["id"])
            if member_id not in by_member:
                continue
            assignment = by_member[member_id].get(str(job["scheduled_date"]))
            base = {
                "member_id": member_id,
                "member_name": member["name"],
                "job_id": int(job["id"]),
                "job_reference": job["reference"],
                "date": job["scheduled_date"],
            }
            if assignment is None:
                if period["status"] == "published":
                    conflicts.append(
                        {
                            **base,
                            "kind": "unrostered_job",
                            "detail": f"{member['name']} has job {job['reference']}"
                            " on a day with no roster assignment",
                        }
                    )
            elif assignment["kind"] == "rest":
                conflicts.append(
                    {
                        **base,
                        "kind": "rest_day_job",
                        "detail": f"{member['name']} has job {job['reference']}"
                        " on a rostered rest day",
                    }
                )
            elif str(job["start_time"]) < str(assignment["start_time"]) or str(
                job["end_time"]
            ) > str(assignment["end_time"]):
                conflicts.append(
                    {
                        **base,
                        "kind": "outside_shift",
                        "detail": f"job {job['reference']} runs {job['start_time']}"
                        f"-{job['end_time']} outside {member['name']}'s shift"
                        f" {assignment['start_time']}-{assignment['end_time']}",
                    }
                )
    for record in leave:
        member_id = int(record["member_id"])
        for day, assignment in sorted(by_member.get(member_id, {}).items()):
            if assignment["kind"] == "work" and str(record["starts_on"]) <= day <= str(
                record["ends_on"]
            ):
                conflicts.append(
                    {
                        "kind": "leave_overlap",
                        "member_id": member_id,
                        "member_name": record["member_name"],
                        "job_id": None,
                        "job_reference": None,
                        "date": day,
                        "detail": f"{record['member_name']} is rostered to work on"
                        f" {day} during approved {record['kind']} leave",
                    }
                )
    conflicts.sort(key=lambda c: (str(c["date"]), str(c["member_name"]), str(c["kind"])))
    return {
        "period_id": period_id,
        "reference": period["reference"],
        "status": period["status"],
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
    }


def roster_fairness(db: Database, period_id: int) -> Row:
    with db.read() as conn:
        period = period_row(conn, period_id)
    per_member: dict[int, Row] = {}
    for assignment in period["assignments"]:
        member_id = int(assignment["member_id"])
        row = per_member.setdefault(
            member_id,
            {
                "member_id": member_id,
                "member_name": assignment["member_name"],
                "work_days": 0,
                "rest_days": 0,
                "weekend_work_days": 0,
                "working_minutes": 0,
            },
        )
        if assignment["kind"] == "work":
            row["work_days"] += 1
            row["working_minutes"] += int(assignment["working_minutes"])
            if date.fromisoformat(str(assignment["work_date"])).weekday() >= 5:
                row["weekend_work_days"] += 1
        else:
            row["rest_days"] += 1
    members = sorted(per_member.values(), key=lambda r: str(r["member_name"]))
    total = sum(int(r["working_minutes"]) for r in members)
    count = len(members)
    mean = Fraction(total, count) if count else Fraction(0)
    for row in members:
        minutes = int(row["working_minutes"])
        row["share_bp"] = round_half_up(Fraction(minutes * 10_000, total)) if total else None
        row["deviation_from_mean_bp"] = (
            round_half_up((Fraction(minutes) - mean) * 10_000 / mean) if mean else None
        )
    minutes_list = [int(r["working_minutes"]) for r in members]
    return {
        "period_id": period_id,
        "reference": period["reference"],
        "member_count": count,
        "total_working_minutes": total,
        "mean_working_minutes": (
            {"numerator": mean.numerator, "denominator": mean.denominator} if count else None
        ),
        "min_working_minutes": min(minutes_list) if minutes_list else None,
        "max_working_minutes": max(minutes_list) if minutes_list else None,
        "range_working_minutes": (max(minutes_list) - min(minutes_list) if minutes_list else None),
        "members": members,
    }
