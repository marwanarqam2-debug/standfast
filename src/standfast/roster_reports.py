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

from datetime import date, timedelta
from fractions import Fraction

from standfast.money import round_half_up
from standfast.roster import period_row
from standfast.settings import setting_values
from standfast.store import Database, Row, fetch_all


def _member_days(assignments: list[Row]) -> dict[int, dict[str, Row]]:
    by_member: dict[int, dict[str, Row]] = {}
    for assignment in assignments:
        by_member.setdefault(int(assignment["member_id"]), {})[str(assignment["work_date"])] = (
            assignment
        )
    return by_member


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
    max_consecutive = int(rules["max_consecutive_days"])
    min_rest = int(rules["min_rest_days_per_week"])
    weekly_cap = int(rules["weekly_cap_minutes"])
    starts = date.fromisoformat(str(period["starts_on"]))
    ends = date.fromisoformat(str(period["ends_on"]))
    all_days = [starts + timedelta(days=i) for i in range((ends - starts).days + 1)]
    violations: list[Row] = []
    for member_id, days in sorted(_member_days(period["assignments"]).items()):
        name = str(next(iter(days.values()))["member_name"])
        run = 0
        run_start: date | None = None
        for day in all_days:
            assignment = days.get(day.isoformat())
            if assignment is not None and assignment["kind"] == "work":
                if run == 0:
                    run_start = day
                run += 1
                if run == max_consecutive + 1:
                    violations.append(
                        {
                            "kind": "max_consecutive_days",
                            "member_id": member_id,
                            "member_name": name,
                            "from_date": run_start.isoformat() if run_start else None,
                            "to_date": day.isoformat(),
                            "observed": run,
                            "limit": max_consecutive,
                            "detail": f"{name} works {run} days in a row (limit {max_consecutive})",
                        }
                    )
            else:
                run = 0
                run_start = None
        # rolling seven-day rest windows fully inside the period
        for offset in range(0, len(all_days) - 6):
            window = all_days[offset : offset + 7]
            stated = [days[d.isoformat()] for d in window if d.isoformat() in days]
            if len(stated) < 7:
                continue
            rest = sum(1 for a in stated if a["kind"] == "rest")
            if rest < min_rest:
                violations.append(
                    {
                        "kind": "min_rest_days_per_week",
                        "member_id": member_id,
                        "member_name": name,
                        "from_date": window[0].isoformat(),
                        "to_date": window[-1].isoformat(),
                        "observed": rest,
                        "limit": min_rest,
                        "detail": f"{name} has {rest} rest day(s) in"
                        f" {window[0].isoformat()} to {window[-1].isoformat()}"
                        f" (minimum {min_rest})",
                    }
                )
        # ISO-week minutes against the labour cap
        weeks: dict[str, int] = {}
        for assignment in days.values():
            if assignment["kind"] != "work":
                continue
            day = date.fromisoformat(str(assignment["work_date"]))
            monday = (day - timedelta(days=day.weekday())).isoformat()
            weeks[monday] = weeks.get(monday, 0) + int(assignment["working_minutes"])
        for monday, minutes in sorted(weeks.items()):
            if minutes > weekly_cap:
                violations.append(
                    {
                        "kind": "weekly_cap_minutes",
                        "member_id": member_id,
                        "member_name": name,
                        "from_date": monday,
                        "to_date": monday,
                        "observed": minutes,
                        "limit": weekly_cap,
                        "detail": f"{name} is rostered {minutes} minutes in the week"
                        f" of {monday} (cap {weekly_cap})",
                    }
                )
    unassigned = []
    for member_id, days in sorted(_member_days(period["assignments"]).items()):
        missing = [d.isoformat() for d in all_days if d.isoformat() not in days]
        if missing:
            unassigned.append(
                {
                    "member_id": member_id,
                    "member_name": str(next(iter(days.values()))["member_name"]),
                    "unassigned_days": missing,
                }
            )
    return {
        "period_id": period_id,
        "reference": period["reference"],
        "status": period["status"],
        "rules": {
            "max_consecutive_days": max_consecutive,
            "min_rest_days_per_week": min_rest,
            "weekly_cap_minutes": weekly_cap,
        },
        "violations": violations,
        "violation_count": len(violations),
        "unassigned": unassigned,
    }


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
