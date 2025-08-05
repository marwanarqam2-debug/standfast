"""Programme phases: planned work, actuals, hire/job links.

A phase is planned work on one site (or none, for off-site
preparation). Its planned end is always derived from start plus
duration, never entered separately, so the two cannot disagree.
Links to the executing hire or job are validated for customer
coherence: a phase of Acme's programme cannot point at another
customer's hire, however the ids were typed.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import StateError, ValidationError
from standfast.programmes import LIVE_PROGRAMME_STATUSES, phase_row, programme_row
from standfast.store import Database, Row, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_not_before,
    require_positive_int,
    require_status,
    require_text,
)


def _live_programme(conn: sqlite3.Connection, programme_id: int) -> Row:
    programme = programme_row(conn, programme_id)
    require_status(
        programme,
        LIVE_PROGRAMME_STATUSES,
        f"programme {programme['reference']} is {programme['status']}; phases are frozen",
        code="programme_transition_invalid",
    )
    return programme


def add_phase(
    db: Database,
    *,
    actor: str,
    programme_id: int,
    name: str,
    planned_start_on: date,
    duration_days: int,
    site_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Add a planned phase; planned end derives from duration."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="phase name")
    require_positive_int(duration_days, field="duration days")
    planned_end = planned_start_on + timedelta(days=duration_days - 1)
    with db.transaction() as conn:
        programme = _live_programme(conn, programme_id)
        if site_id is not None:
            site = require_row(
                conn,
                "SELECT * FROM sites WHERE id = ?",
                (site_id,),
                f"site {site_id} does not exist",
                code="site_not_found",
            )
            if int(site["customer_id"]) != int(programme["customer_id"]):
                raise ValidationError(
                    "site belongs to a different customer than the programme",
                    code="programme_phase_site_mismatch",
                )
        cursor = conn.execute(
            "INSERT INTO programme_phases (programme_id, name, site_id,"
            " planned_start_on, duration_days, planned_end_on, notes,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                programme_id,
                clean_name,
                site_id,
                planned_start_on.isoformat(),
                duration_days,
                planned_end.isoformat(),
                optional_text(notes, field="phase notes"),
                actor,
                db.now_iso(),
            ),
        )
        phase_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "programme.phase_add",
            "programme",
            programme_id,
            {"phase_id": phase_id, "name": clean_name, "duration_days": duration_days},
        )
        return phase_row(conn, phase_id)


def reschedule_phase(
    db: Database,
    *,
    actor: str,
    phase_id: int,
    planned_start_on: date,
    duration_days: int | None = None,
) -> Row:
    """Move a still-planned phase; started phases keep their plan."""
    actor = require_actor(actor)
    if duration_days is not None:
        require_positive_int(duration_days, field="duration days")
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        _live_programme(conn, int(phase["programme_id"]))
        require_status(
            phase,
            ("planned",),
            f"phase {phase['name']} is {phase['status']} and cannot be rescheduled",
            code="programme_phase_transition_invalid",
        )
        duration = duration_days if duration_days is not None else int(phase["duration_days"])
        planned_end = planned_start_on + timedelta(days=duration - 1)
        conn.execute(
            "UPDATE programme_phases SET planned_start_on = ?, duration_days = ?,"
            " planned_end_on = ? WHERE id = ?",
            (planned_start_on.isoformat(), duration, planned_end.isoformat(), phase_id),
        )
        db.audit(
            conn,
            actor,
            "programme.phase_reschedule",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "planned_start_on": planned_start_on.isoformat()},
        )
        return phase_row(conn, phase_id)


def start_phase(db: Database, *, actor: str, phase_id: int, actual_start_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        _live_programme(conn, int(phase["programme_id"]))
        require_status(
            phase,
            ("planned",),
            f"phase {phase['name']} is {phase['status']} and cannot start",
            code="programme_phase_transition_invalid",
        )
        conn.execute(
            "UPDATE programme_phases SET status = 'in_progress', actual_start_on = ? WHERE id = ?",
            (actual_start_on.isoformat(), phase_id),
        )
        db.audit(
            conn,
            actor,
            "programme.phase_start",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "actual_start_on": actual_start_on.isoformat()},
        )
        return phase_row(conn, phase_id)


def complete_phase(db: Database, *, actor: str, phase_id: int, actual_end_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        _live_programme(conn, int(phase["programme_id"]))
        require_status(
            phase,
            ("in_progress",),
            f"phase {phase['name']} is {phase['status']} and cannot complete",
            code="programme_phase_transition_invalid",
        )
        require_date_not_before(
            actual_end_on,
            phase["actual_start_on"],
            "phase ends before it started",
            code="programme_phase_dates_invalid",
        )
        conn.execute(
            "UPDATE programme_phases SET status = 'completed', actual_end_on = ? WHERE id = ?",
            (actual_end_on.isoformat(), phase_id),
        )
        db.audit(
            conn,
            actor,
            "programme.phase_complete",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "actual_end_on": actual_end_on.isoformat()},
        )
        return phase_row(conn, phase_id)


def cancel_phase(db: Database, *, actor: str, phase_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        _live_programme(conn, int(phase["programme_id"]))
        require_status(
            phase,
            ("planned", "in_progress"),
            f"phase {phase['name']} is {phase['status']} and cannot be cancelled",
            code="programme_phase_transition_invalid",
        )
        conn.execute(
            "UPDATE programme_phases SET status = 'cancelled', notes = ? WHERE id = ?",
            (clean_reason, phase_id),
        )
        db.audit(
            conn,
            actor,
            "programme.phase_cancel",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "reason": clean_reason},
        )
        return phase_row(conn, phase_id)


def link_phase_hire(db: Database, *, actor: str, phase_id: int, hire_id: int) -> Row:
    """Link the executing hire; its customer must match the programme."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        programme = _live_programme(conn, int(phase["programme_id"]))
        hire = require_row(
            conn,
            "SELECT * FROM hires WHERE id = ?",
            (hire_id,),
            f"hire {hire_id} does not exist",
            code="hire_not_found",
        )
        if int(hire["customer_id"]) != int(programme["customer_id"]):
            raise ValidationError(
                "hire belongs to a different customer than the programme",
                code="programme_phase_hire_mismatch",
            )
        if (
            phase["site_id"] is not None
            and hire["site_id"] is not None
            and int(hire["site_id"]) != int(phase["site_id"])
        ):
            raise ValidationError(
                "hire is for a different site than the phase",
                code="programme_phase_hire_mismatch",
            )
        conn.execute("UPDATE programme_phases SET hire_id = ? WHERE id = ?", (hire_id, phase_id))
        db.audit(
            conn,
            actor,
            "programme.phase_link_hire",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "hire_id": hire_id},
        )
        return phase_row(conn, phase_id)


def link_phase_job(db: Database, *, actor: str, phase_id: int, job_id: int) -> Row:
    """Link the executing job; customer/site must not contradict."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        phase = phase_row(conn, phase_id)
        programme = _live_programme(conn, int(phase["programme_id"]))
        job = require_row(
            conn,
            "SELECT * FROM jobs WHERE id = ?",
            (job_id,),
            f"job {job_id} does not exist",
            code="job_not_found",
        )
        if job["customer_id"] is not None and int(job["customer_id"]) != int(
            programme["customer_id"]
        ):
            raise ValidationError(
                "job belongs to a different customer than the programme",
                code="programme_phase_job_mismatch",
            )
        if (
            phase["site_id"] is not None
            and job["site_id"] is not None
            and int(job["site_id"]) != int(phase["site_id"])
        ):
            raise ValidationError(
                "job is for a different site than the phase",
                code="programme_phase_job_mismatch",
            )
        if job["status"] == "cancelled":
            raise StateError(
                f"job {job['reference']} is cancelled and cannot execute a phase",
                code="programme_phase_job_mismatch",
            )
        conn.execute("UPDATE programme_phases SET job_id = ? WHERE id = ?", (job_id, phase_id))
        db.audit(
            conn,
            actor,
            "programme.phase_link_job",
            "programme",
            int(phase["programme_id"]),
            {"phase_id": phase_id, "job_id": job_id},
        )
        return phase_row(conn, phase_id)
