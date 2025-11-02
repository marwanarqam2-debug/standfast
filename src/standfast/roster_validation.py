"""Roster rest-rule validation over stated assignments.

Pure over a period row (with assignments) and the rule values, so
publishing can validate inside its own transaction and the
report can validate read-only with the same code. Only stated
assignments count: a day with no assignment is neither work nor
rest, and breaks a consecutive run -- gaps are reported
separately as unassigned days for members in the period.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.store import Row


def member_days(assignments: list[Row]) -> dict[int, dict[str, Row]]:
    by_member: dict[int, dict[str, Row]] = {}
    for assignment in assignments:
        by_member.setdefault(int(assignment["member_id"]), {})[str(assignment["work_date"])] = (
            assignment
        )
    return by_member


def validate_assignments(period: Row, rules: dict[str, object]) -> Row:
    max_consecutive = int(rules["max_consecutive_days"])
    min_rest = int(rules["min_rest_days_per_week"])
    weekly_cap = int(rules["weekly_cap_minutes"])
    starts = date.fromisoformat(str(period["starts_on"]))
    ends = date.fromisoformat(str(period["ends_on"]))
    all_days = [starts + timedelta(days=i) for i in range((ends - starts).days + 1)]
    violations: list[Row] = []
    for member_id, days in sorted(member_days(period["assignments"]).items()):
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
    for member_id, days in sorted(member_days(period["assignments"]).items()):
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
        "period_id": period["id"],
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
