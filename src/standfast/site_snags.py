"""Weather delays and snagging: what stopped work, what is not right.

A weather delay records lost minutes against a job and suggests a
reschedule by the same lost time -- a suggestion the planner can
act on, never an automatic move. A snag is a defect on a hire
tracked open -> in progress -> rectified -> verified, with
verification segregated from rectification.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.jobs import reschedule_job
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_text,
)

WEATHER_CONDITIONS = ("rain", "wind", "frost", "snow", "heat", "lightning", "other")
SNAG_SEVERITIES = ("minor", "major", "critical")
SNAG_STATUSES = ("open", "in_progress", "rectified", "verified", "rejected")


def record_weather_delay(
    db: Database,
    *,
    actor: str,
    job_id: int,
    delay_date: date,
    condition: str,
    lost_minutes: int,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_condition = require_choice(condition, WEATHER_CONDITIONS, field="weather condition")
    if lost_minutes <= 0 or lost_minutes > 1440:
        raise ValidationError(
            "lost minutes must be between 1 and 1440", code="weather_lost_minutes"
        )
    with db.transaction() as conn:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if job is None:
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        if job["status"] == "cancelled":
            raise StateError("a cancelled job cannot lose time", code="weather_job_cancelled")
        cursor = conn.execute(
            "INSERT INTO weather_delays (job_id, delay_date, condition,"
            " lost_minutes, notes, recorded_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                delay_date.isoformat(),
                clean_condition,
                lost_minutes,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        delay_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="weather.delay.record",
            entity_type="weather_delay",
            entity_id=delay_id,
            detail={"job_id": job_id, "condition": clean_condition, "lost_minutes": lost_minutes},
        )
        row = _delay_row(conn, delay_id)
    return _with_suggestion(row)


def _delay_row(conn: sqlite3.Connection, delay_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT w.*, j.reference AS job_reference, j.scheduled_date,"
        " j.start_time, j.end_time, j.status AS job_status"
        " FROM weather_delays w JOIN jobs j ON j.id = w.job_id WHERE w.id = ?",
        (delay_id,),
    )
    if row is None:
        raise NotFoundError(f"weather delay {delay_id} does not exist", code="weather_not_found")
    return row


def _with_suggestion(row: Row) -> Row:
    """Suggest pushing the job by the lost time, in whole days.

    Lost minutes within a day suggest extending that day; the
    suggestion is expressed as a new end time when it fits the
    day, otherwise the next working date at the original times.
    """
    lost = int(row["lost_minutes"])
    end_hours, end_minutes = str(row["end_time"]).split(":")
    new_end = int(end_hours) * 60 + int(end_minutes) + lost
    scheduled = date.fromisoformat(str(row["scheduled_date"]))
    if new_end < 24 * 60:
        row["reschedule_suggestion"] = {
            "action": "extend_day",
            "date": scheduled.isoformat(),
            "start_time": row["start_time"],
            "end_time": f"{new_end // 60:02d}:{new_end % 60:02d}",
            "reason": f"{lost} minutes lost to {row['condition']}",
        }
    else:
        row["reschedule_suggestion"] = {
            "action": "move_day",
            "date": (scheduled + timedelta(days=1)).isoformat(),
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "reason": f"{lost} minutes lost to {row['condition']} does not fit the day",
        }
    return row


def list_weather_delays(db: Database, *, job_id: int | None = None) -> list[Row]:
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT w.*, j.reference AS job_reference, j.scheduled_date,"
            " j.start_time, j.end_time, j.status AS job_status"
            " FROM weather_delays w JOIN jobs j ON j.id = w.job_id"
            " WHERE (? IS NULL OR w.job_id = ?) ORDER BY w.delay_date DESC, w.id DESC",
            (job_id, job_id),
        )
    return [_with_suggestion(row) for row in rows]


def weather_delay_report(db: Database, *, date_from: date, date_to: date) -> Row:
    if date_to < date_from:
        raise ValidationError("report end is before its start", code="weather_report_range")
    with db.read() as conn:
        by_condition = fetch_all(
            conn,
            "SELECT condition, COUNT(*) AS delays,"
            " COALESCE(SUM(lost_minutes), 0) AS lost_minutes"
            " FROM weather_delays WHERE delay_date BETWEEN ? AND ?"
            " GROUP BY condition ORDER BY lost_minutes DESC, condition",
            (date_from.isoformat(), date_to.isoformat()),
        )
        total = fetch_one(
            conn,
            "SELECT COUNT(*) AS delays, COALESCE(SUM(lost_minutes), 0) AS lost_minutes,"
            " COUNT(DISTINCT job_id) AS jobs_affected FROM weather_delays"
            " WHERE delay_date BETWEEN ? AND ?",
            (date_from.isoformat(), date_to.isoformat()),
        )
    assert total is not None
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "delays": int(total["delays"]),
        "lost_minutes": int(total["lost_minutes"]),
        "lost_hours": round(int(total["lost_minutes"]) / 60, 2),
        "jobs_affected": int(total["jobs_affected"]),
        "by_condition": by_condition,
    }


# -- snags -----------------------------------------------------------------


def _snag_row(conn: sqlite3.Connection, snag_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT s.*, h.reference AS hire_reference, c.name AS customer_name,"
        " site.name AS site_name FROM snags s"
        " JOIN hires h ON h.id = s.hire_id"
        " JOIN customers c ON c.id = h.customer_id"
        " LEFT JOIN sites site ON site.id = s.site_id WHERE s.id = ?",
        (snag_id,),
    )
    if row is None:
        raise NotFoundError(f"snag {snag_id} does not exist", code="snag_not_found")
    return row


def _with_age(row: Row, as_of: date) -> Row:
    raised = date.fromisoformat(str(row["raised_on"]))
    row["age_days"] = (as_of - raised).days
    row["overdue"] = bool(
        row["due_on"]
        and row["status"] in ("open", "in_progress")
        and as_of.isoformat() > str(row["due_on"])
    )
    return row


def raise_snag(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    title: str,
    raised_on: date,
    severity: str = "minor",
    description: str | None = None,
    due_on: date | None = None,
    assigned_to: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="snag title")
    clean_severity = require_choice(severity, SNAG_SEVERITIES, field="snag severity")
    if due_on is not None and due_on < raised_on:
        raise ValidationError("snag due date is before it was raised", code="snag_due_date")
    with db.transaction() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        if hire["status"] in ("cancelled", "closed"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; snags belong to live hires",
                code="snag_hire_state",
            )
        cursor = conn.execute(
            "INSERT INTO snags (reference, hire_id, site_id, title, description,"
            " severity, status, raised_by, raised_on, due_on, assigned_to,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)",
            (
                hire_id,
                hire["site_id"],
                clean_title,
                optional_text(description, field="description", max_length=2000),
                clean_severity,
                actor,
                raised_on.isoformat(),
                due_on.isoformat() if due_on else None,
                optional_text(assigned_to, field="assigned to", max_length=100),
                db.now_iso(),
            ),
        )
        snag_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "snags", snag_id, "SNG")
        db.audit(
            conn,
            actor=actor,
            action="snag.raise",
            entity_type="snag",
            entity_id=snag_id,
            detail={"reference": reference, "hire_id": hire_id, "severity": clean_severity},
        )
        row = _snag_row(conn, snag_id)
    return _with_age(row, raised_on)


def get_snag(db: Database, snag_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _with_age(_snag_row(conn, snag_id), as_of or date.today())


def list_snags(
    db: Database,
    *,
    hire_id: int | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, SNAG_STATUSES, field="snag status")
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.*, h.reference AS hire_reference, c.name AS customer_name,"
            " site.name AS site_name FROM snags s"
            " JOIN hires h ON h.id = s.hire_id"
            " JOIN customers c ON c.id = h.customer_id"
            " LEFT JOIN sites site ON site.id = s.site_id"
            " WHERE (? IS NULL OR s.hire_id = ?) AND (? IS NULL OR s.status = ?)"
            " ORDER BY CASE s.severity WHEN 'critical' THEN 0"
            " WHEN 'major' THEN 1 ELSE 2 END, s.raised_on, s.id",
            (hire_id, hire_id, status, status),
        )
    return [_with_age(row, effective) for row in rows]


def _snag_transition(
    db: Database,
    *,
    actor: str,
    snag_id: int,
    action: str,
    on_date: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    transitions = {
        "start": (("open",), "in_progress"),
        "rectify": (("open", "in_progress"), "rectified"),
        "verify": (("rectified",), "verified"),
        "reject": (("open", "in_progress"), "rejected"),
        "reopen": (("rectified", "verified", "rejected"), "open"),
    }
    sources, target = transitions[action]
    if action == "reject":
        notes = require_text(notes or "", field="reject reason")
    with db.transaction() as conn:
        row = _snag_row(conn, snag_id)
        if row["status"] not in sources:
            raise StateError(
                f"snag {row['reference']} is {row['status']}; cannot {action}",
                code="snag_state",
            )
        if action == "verify" and actor == row["rectified_by"]:
            raise ConflictError(
                "the person who rectified a snag cannot verify it",
                code="snag_verify_segregation",
            )
        if on_date.isoformat() < str(row["raised_on"]):
            raise ValidationError(f"{action} date is before the snag was raised", code="snag_date")
        if action == "rectify":
            conn.execute(
                "UPDATE snags SET status = 'rectified', rectified_by = ?,"
                " rectified_on = ?, rectification_notes = ? WHERE id = ?",
                (
                    actor,
                    on_date.isoformat(),
                    optional_text(notes, field="rectification notes", max_length=2000),
                    snag_id,
                ),
            )
        elif action == "verify":
            conn.execute(
                "UPDATE snags SET status = 'verified', verified_by = ?,"
                " verified_on = ? WHERE id = ?",
                (actor, on_date.isoformat(), snag_id),
            )
        elif action == "reject":
            conn.execute(
                "UPDATE snags SET status = 'rejected', reject_reason = ? WHERE id = ?",
                (notes, snag_id),
            )
        elif action == "reopen":
            conn.execute(
                "UPDATE snags SET status = 'open', rectified_by = NULL,"
                " rectified_on = NULL, rectification_notes = NULL,"
                " verified_by = NULL, verified_on = NULL,"
                " reject_reason = NULL WHERE id = ?",
                (snag_id,),
            )
        else:
            conn.execute("UPDATE snags SET status = 'in_progress' WHERE id = ?", (snag_id,))
        db.audit(
            conn,
            actor=actor,
            action=f"snag.{action}",
            entity_type="snag",
            entity_id=snag_id,
            detail={"from": row["status"], "to": target, "notes": notes},
        )
        updated = _snag_row(conn, snag_id)
    return _with_age(updated, on_date)


def start_snag(db: Database, *, actor: str, snag_id: int, on_date: date) -> Row:
    return _snag_transition(db, actor=actor, snag_id=snag_id, action="start", on_date=on_date)


def rectify_snag(
    db: Database, *, actor: str, snag_id: int, on_date: date, notes: str | None = None
) -> Row:
    return _snag_transition(
        db, actor=actor, snag_id=snag_id, action="rectify", on_date=on_date, notes=notes
    )


def verify_snag(db: Database, *, actor: str, snag_id: int, on_date: date) -> Row:
    return _snag_transition(db, actor=actor, snag_id=snag_id, action="verify", on_date=on_date)


def reject_snag(db: Database, *, actor: str, snag_id: int, on_date: date, reason: str) -> Row:
    return _snag_transition(
        db, actor=actor, snag_id=snag_id, action="reject", on_date=on_date, notes=reason
    )


def reopen_snag(db: Database, *, actor: str, snag_id: int, on_date: date) -> Row:
    return _snag_transition(db, actor=actor, snag_id=snag_id, action="reopen", on_date=on_date)


def snag_report(db: Database, *, as_of: date) -> Row:
    rows = list_snags(db, as_of=as_of)
    by_status = {status: 0 for status in SNAG_STATUSES}
    by_severity = {severity: 0 for severity in SNAG_SEVERITIES}
    for row in rows:
        by_status[str(row["status"])] += 1
        if row["status"] in ("open", "in_progress", "rectified"):
            by_severity[str(row["severity"])] += 1
    ageing = {"0_7_days": 0, "8_30_days": 0, "over_30_days": 0}
    for row in rows:
        if row["status"] in ("open", "in_progress"):
            age = int(row["age_days"])
            bucket = "0_7_days" if age <= 7 else "8_30_days" if age <= 30 else "over_30_days"
            ageing[bucket] += 1
    return {
        "as_of": as_of.isoformat(),
        "by_status": by_status,
        "open_by_severity": by_severity,
        "open_ageing": ageing,
        "overdue": [row for row in rows if row["overdue"]],
        "oldest_open": next(
            (row for row in rows if row["status"] in ("open", "in_progress")), None
        ),
    }


def apply_weather_reschedule(db: Database, *, actor: str, delay_id: int) -> Row:
    """Act on a delay's suggestion: move the job by the lost time.

    Explicit, never automatic. The move goes through the normal
    reschedule path, so diary conflicts, hire state and the
    induction gate are all re-checked; a clash refuses the move
    and leaves the job where it was.
    """
    actor = require_actor(actor)
    with db.read() as conn:
        row = _delay_row(conn, delay_id)
    suggestion = _with_suggestion(row)["reschedule_suggestion"]
    job = reschedule_job(
        db,
        actor=actor,
        job_id=int(row["job_id"]),
        scheduled_date=date.fromisoformat(str(suggestion["date"])),
        start_time=str(suggestion["start_time"]),
        end_time=str(suggestion["end_time"]),
    )
    return {"delay_id": delay_id, "suggestion": suggestion, "job": job}
