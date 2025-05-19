"""Weather reports: job risk, postponement, lost time.

Risk is derived, never stored on the job: a forecast that changes
changes the flag, and the flag always names the record and the
thresholds behind it. Unknown weather is reported as unknown --
a job with no forecast is not a job with good weather.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import NotFoundError, ValidationError
from standfast.jobs import reschedule_job
from standfast.site_snags import weather_delay_report
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor
from standfast.weather import HEIGHT_KINDS, active_weather_record, breaches, thresholds

MAX_HORIZON_DAYS = 31


def _applicable(conn: sqlite3.Connection, *, on_date: date, site_id: int | None) -> Row | None:
    return active_weather_record(conn, kind="forecast", on_date=on_date, site_id=site_id)


def _suggestion(
    db: Database, *, from_date: date, site_id: int | None, horizon_days: int, limits: Row
) -> Row:
    """First later date with a forecast inside the thresholds.

    Dates with no forecast are skipped, not assumed clear; if the
    whole horizon is unknown or breaching, that is stated.
    """
    with db.read() as conn:
        for offset in range(1, horizon_days + 1):
            candidate = from_date + timedelta(days=offset)
            record = _applicable(conn, on_date=candidate, site_id=site_id)
            if record is None:
                continue
            if not breaches(record, limits):
                return {
                    "action": "postpone_to",
                    "date": candidate.isoformat(),
                    "days_later": offset,
                    "forecast_reference": record["reference"],
                    "reason": "first forecast inside the weather thresholds",
                }
    return {
        "action": "none",
        "date": None,
        "days_later": None,
        "forecast_reference": None,
        "reason": f"no forecast inside the thresholds in the next {horizon_days} days",
    }


def job_weather_risk(db: Database, *, date_from: date, date_to: date) -> Row:
    """Scheduled jobs in a range with their derived weather risk."""
    if date_to < date_from:
        raise ValidationError("date range ends before it starts", code="weather_range_invalid")
    limits = thresholds(db)
    with db.read() as conn:
        jobs = fetch_all(
            conn,
            "SELECT j.*, s.name AS site_name FROM jobs j"
            " LEFT JOIN sites s ON s.id = j.site_id"
            " WHERE j.scheduled_date BETWEEN ? AND ?"
            " AND j.status IN ('scheduled', 'in_progress')"
            " ORDER BY j.scheduled_date, j.start_time, j.id",
            (date_from.isoformat(), date_to.isoformat()),
        )
        rows: list[Row] = []
        for job in jobs:
            on_date = date.fromisoformat(str(job["scheduled_date"]))
            record = _applicable(
                conn,
                on_date=on_date,
                site_id=int(job["site_id"]) if job["site_id"] is not None else None,
            )
            if record is None:
                risk, found = "unknown", []
            else:
                found = breaches(record, limits)
                risk = "at_risk" if found else "clear"
            rows.append(
                {
                    "job_id": int(job["id"]),
                    "job_reference": job["reference"],
                    "kind": job["kind"],
                    "height_work": job["kind"] in HEIGHT_KINDS,
                    "scheduled_date": job["scheduled_date"],
                    "start_time": job["start_time"],
                    "end_time": job["end_time"],
                    "site_id": job["site_id"],
                    "site_name": job["site_name"],
                    "risk": risk,
                    "breaches": found,
                    "forecast_reference": record["reference"] if record else None,
                }
            )
    for row in rows:
        if row["risk"] == "at_risk":
            row["postponement"] = _suggestion(
                db,
                from_date=date.fromisoformat(str(row["scheduled_date"])),
                site_id=int(row["site_id"]) if row["site_id"] is not None else None,
                horizon_days=14,
                limits=limits,
            )
        else:
            row["postponement"] = None
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "thresholds": limits,
        "jobs": rows,
        "at_risk": sum(1 for row in rows if row["risk"] == "at_risk"),
        "unknown": sum(1 for row in rows if row["risk"] == "unknown"),
        "clear": sum(1 for row in rows if row["risk"] == "clear"),
        "exit_code": 1 if any(row["risk"] in ("at_risk", "unknown") for row in rows) else 0,
    }


def postponement_suggestion(db: Database, *, job_id: int, horizon_days: int = 14) -> Row:
    """Where one job could move to, by forecast; never moves it."""
    if not 1 <= horizon_days <= MAX_HORIZON_DAYS:
        raise ValidationError(
            f"horizon must be 1-{MAX_HORIZON_DAYS} days", code="weather_horizon_invalid"
        )
    limits = thresholds(db)
    with db.read() as conn:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if job is None:
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        on_date = date.fromisoformat(str(job["scheduled_date"]))
        site_id = int(job["site_id"]) if job["site_id"] is not None else None
        record = _applicable(conn, on_date=on_date, site_id=site_id)
    found = breaches(record, limits) if record else []
    result: Row = {
        "job_id": job_id,
        "job_reference": job["reference"],
        "scheduled_date": job["scheduled_date"],
        "risk": "unknown" if record is None else ("at_risk" if found else "clear"),
        "breaches": found,
        "thresholds": limits,
        "postponement": None,
        "exit_code": 0 if record is not None and not found else 1,
    }
    if result["risk"] == "at_risk":
        result["postponement"] = _suggestion(
            db, from_date=on_date, site_id=site_id, horizon_days=horizon_days, limits=limits
        )
    return result


def weather_lost_time_report(db: Database, *, date_from: date, date_to: date) -> Row:
    """Lost minutes beside the weather that caused them.

    Delay minutes come from the existing weather-delay record;
    breach days count active observations meeting a threshold.
    The two are reported side by side, never merged into a
    invented cost.
    """
    delays = weather_delay_report(db, date_from=date_from, date_to=date_to)
    limits = thresholds(db)
    with db.read() as conn:
        observations = fetch_all(
            conn,
            "SELECT * FROM weather_records WHERE kind = 'observation'"
            " AND status = 'active' AND valid_date BETWEEN ? AND ?"
            " ORDER BY valid_date, id",
            (date_from.isoformat(), date_to.isoformat()),
        )
        forecasts = fetch_all(
            conn,
            "SELECT * FROM weather_records WHERE kind = 'forecast'"
            " AND status = 'active' AND valid_date BETWEEN ? AND ?"
            " ORDER BY valid_date, id",
            (date_from.isoformat(), date_to.isoformat()),
        )
    breach_observations = [row for row in observations if breaches(row, limits)]
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "thresholds": limits,
        "delays": delays["delays"],
        "lost_minutes": delays["lost_minutes"],
        "lost_hours": delays["lost_hours"],
        "jobs_affected": delays["jobs_affected"],
        "by_condition": delays["by_condition"],
        "observation_days": len({str(row["valid_date"]) for row in observations}),
        "breach_observation_days": len({str(row["valid_date"]) for row in breach_observations}),
        "breach_observations": [
            {
                "reference": row["reference"],
                "valid_date": row["valid_date"],
                "site_id": row["site_id"],
                "breaches": breaches(row, limits),
            }
            for row in breach_observations
        ],
        "forecast_breach_days": len(
            {str(row["valid_date"]) for row in forecasts if breaches(row, limits)}
        ),
    }


def apply_postponement(db: Database, *, actor: str, job_id: int, horizon_days: int = 14) -> Row:
    """Move an at-risk job to its suggested date, rechecking conflicts.

    The suggestion is recomputed at apply time, never trusted
    from an earlier report: if the forecast changed, the job
    moves to the new first clear date or refuses with the reason.
    Times, crew and vehicle carry over; ``reschedule_job``
    rechecks diary conflicts and hire state.
    """
    actor = require_actor(actor)
    suggestion = postponement_suggestion(db, job_id=job_id, horizon_days=horizon_days)
    if suggestion["risk"] != "at_risk":
        raise ValidationError(
            f"job {suggestion['job_reference']} is {suggestion['risk']}, not at"
            " risk; nothing to postpone",
            code="weather_not_at_risk",
        )
    postponement = suggestion["postponement"]
    if not postponement or postponement["action"] != "postpone_to":
        raise ValidationError(
            f"no forecast inside the thresholds in the next {horizon_days} days;"
            " the job stays where it is",
            code="weather_no_clear_date",
        )
    with db.read() as conn:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
    assert job is not None  # postponement_suggestion proved it exists
    moved = reschedule_job(
        db,
        actor=actor,
        job_id=job_id,
        scheduled_date=date.fromisoformat(str(postponement["date"])),
        start_time=str(job["start_time"]),
        end_time=str(job["end_time"]),
    )
    moved["postponed_from"] = suggestion["scheduled_date"]
    moved["postponement"] = postponement
    moved["breaches"] = suggestion["breaches"]
    return moved


def weather_coverage(db: Database, *, as_of: date, days: int = 14) -> Row:
    """Forecast coverage for the coming days, gaps named.

    A planning horizon is only as good as its forecasts: each
    date states whether a general forecast exists, whether it
    breaches, and how many jobs are scheduled into it.
    """
    if not 1 <= days <= 31:
        raise ValidationError("coverage horizon must be 1-31 days", code="weather_horizon_invalid")
    limits = thresholds(db)
    rows: list[Row] = []
    with db.read() as conn:
        for offset in range(days):
            on_date = as_of + timedelta(days=offset)
            record = active_weather_record(conn, kind="forecast", on_date=on_date, site_id=None)
            jobs = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM jobs WHERE scheduled_date = ?"
                " AND status IN ('scheduled', 'in_progress')",
                (on_date.isoformat(),),
            )
            found = breaches(record, limits) if record else []
            rows.append(
                {
                    "date": on_date.isoformat(),
                    "known": record is not None,
                    "forecast_reference": record["reference"] if record else None,
                    "condition": record["condition"] if record else None,
                    "at_risk": bool(found) if record else None,
                    "breaches": found,
                    "jobs_scheduled": int((jobs or {}).get("n") or 0),
                }
            )
    return {
        "as_of": as_of.isoformat(),
        "days": days,
        "thresholds": limits,
        "coverage": rows,
        "known_days": sum(1 for row in rows if row["known"]),
        "unknown_days": sum(1 for row in rows if not row["known"]),
        "breach_days": sum(1 for row in rows if row["at_risk"]),
        "exit_code": 1 if any(not row["known"] and row["jobs_scheduled"] for row in rows) else 0,
    }
