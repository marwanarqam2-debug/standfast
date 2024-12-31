"""Crews, vehicles and the jobs they are booked onto.

A job is one visit: erect, dismantle, inspect, deliver, collect or repair,
on a date, between two times, optionally with a crew and a vehicle. The
rules that keep the diary honest:

* A crew or vehicle cannot be in two places at once. Overlapping jobs on
  the same date for the same crew or vehicle are refused inside the same
  ``BEGIN IMMEDIATE`` transaction that writes the job; back-to-back jobs
  (one ends exactly when the next starts) are fine.
* A job kind only makes sense against certain hire states: you cannot
  dismantle a scaffold that was never erected, inspect one that is not on
  hire, or book anything against a cancelled or closed hire.
* Jobs move ``scheduled -> in_progress -> completed``, and may be
  cancelled from either live state. Completed and cancelled are terminal.
* When certification requirements are configured, scheduling or
  rescheduling refuses a crew whose members lack a card the job kind
  requires on that date, naming every gap. Jobs already in the diary
  are grandfathered: they are never re-checked retrospectively, only
  new or moved work must comply (see :mod:`standfast.eligibility`).
* A crew with a member on approved leave, or under an availability
  exception overlapping the job window, cannot be scheduled or
  rescheduled onto that date; the refusal names every member away.
  Leave approved after booking is grandfathered and reported at
  approval time instead (see :mod:`standfast.leave`).
* A job flagged ``permit_required`` cannot start without an approved
  permit covering its date (see :mod:`standfast.permits`), and one
  flagged ``rams_required`` needs an approved risk assessment (see
  :mod:`standfast.risk_assessments`); unflagged jobs, including all
  pre-migration bookings, start as before.
* A hire carrying an active red scaffold tag is do-not-use:
  erect/deliver/collect jobs cannot start until reassessment
  clears it; inspect/repair/dismantle -- the remedy -- still can
  (see :mod:`standfast.scaffold_tags`).
* With ``sites.require_inductions`` switched on, scheduling or
  rescheduling refuses a crew whose active members lack a valid
  induction for the job's site on that date; off by default, so
  existing diaries are grandfathered (see :mod:`standfast.site_ops`).

Completing an ``inspect`` job may record the inspection in the same
transaction (see :mod:`standfast.inspections`), so the diary and the
statutory record can never disagree about whether the visit happened.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.job_checks import check_crew_vehicle, check_diary_conflicts
from standfast.permits import check_job_permit
from standfast.references import assign_reference
from standfast.risk_assessments import check_job_rams
from standfast.scaffold_tags import check_tag_gate
from standfast.site_ops import check_job_induction
from standfast.store import Database, Row, fetch_one, require_row
from standfast.validate import (
    optional_text,
    parse_time,
    require_actor,
    require_choice,
    require_time_range,
)

JOB_KINDS = ("erect", "dismantle", "inspect", "deliver", "collect", "repair")
JOB_STATUSES = ("scheduled", "in_progress", "completed", "cancelled")

# Which hire states each job kind may be booked against. Kinds absent from
# a hire's state are refused; cancelled/closed hires accept nothing.
HIRE_STATES_FOR_KIND: dict[str, tuple[str, ...]] = {
    "erect": ("reserved", "on_hire"),
    "dismantle": ("on_hire", "off_hired"),
    "inspect": ("on_hire",),
    "deliver": ("reserved", "on_hire"),
    "collect": ("on_hire", "off_hired"),
    "repair": ("reserved", "on_hire", "off_hired"),
}
HIRE_REQUIRED_KINDS = ("erect", "dismantle", "inspect")

JOB_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "scheduled": ("in_progress", "cancelled"),
    "in_progress": ("completed", "cancelled"),
    "completed": (),
    "cancelled": (),
}

__all__ = [
    "HIRE_REQUIRED_KINDS",
    "HIRE_STATES_FOR_KIND",
    "JOB_KINDS",
    "JOB_SELECT",
    "JOB_STATUSES",
    "JOB_TRANSITIONS",
    "cancel_job",
    "check_crew_vehicle",
    "check_diary_conflicts",
    "complete_job",
    "reschedule_job",
    "schedule_job",
    "start_job",
]

JOB_SELECT = (
    "SELECT j.*, h.reference AS hire_reference, c.name AS customer_name,"
    " s.name AS site_name, cr.name AS crew_name, v.registration AS vehicle_registration"
    " FROM jobs j"
    " LEFT JOIN hires h ON h.id = j.hire_id"
    " LEFT JOIN customers c ON c.id = j.customer_id"
    " LEFT JOIN sites s ON s.id = j.site_id"
    " LEFT JOIN crews cr ON cr.id = j.crew_id"
    " LEFT JOIN vehicles v ON v.id = j.vehicle_id"
)


# -- jobs --------------------------------------------------------------------


def _job_row(conn: sqlite3.Connection, job_id: int) -> Row:
    return require_row(
        conn,
        JOB_SELECT + " WHERE j.id = ?",
        (job_id,),
        f"job {job_id} does not exist",
        code="job_not_found",
    )


def _check_hire_for_kind(conn: sqlite3.Connection, kind: str, hire_id: int | None) -> Row | None:
    if hire_id is None:
        if kind in HIRE_REQUIRED_KINDS:
            raise ValidationError(
                f"a {kind} job needs a hire (--hire-id)", code="job_hire_required"
            )
        return None
    hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
    if hire is None:
        raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
    if hire["status"] not in HIRE_STATES_FOR_KIND[kind]:
        allowed = ", ".join(HIRE_STATES_FOR_KIND[kind])
        raise StateError(
            f"hire {hire['reference']} is {hire['status']}; a {kind} job needs "
            f"a hire that is {allowed}",
            code="job_hire_state_invalid",
        )
    return hire


def schedule_job(
    db: Database,
    *,
    actor: str,
    kind: str,
    scheduled_date: date,
    start_time: str,
    end_time: str,
    hire_id: int | None = None,
    customer_id: int | None = None,
    site_id: int | None = None,
    crew_id: int | None = None,
    vehicle_id: int | None = None,
    permit_required: bool = False,
    rams_required: bool = False,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, JOB_KINDS, field="job kind")
    clean_start = parse_time(start_time, field="start time")
    clean_end = parse_time(end_time, field="end time")
    require_time_range(clean_start, clean_end)
    with db.transaction() as conn:
        hire = _check_hire_for_kind(conn, clean_kind, hire_id)
        if hire is not None:
            if customer_id is not None and customer_id != int(hire["customer_id"]):
                raise ValidationError(
                    f"hire {hire['reference']} belongs to customer "
                    f"{hire['customer_id']}, not customer {customer_id}",
                    code="job_customer_mismatch",
                )
            customer_id = int(hire["customer_id"])
            if site_id is None and hire["site_id"] is not None:
                site_id = int(hire["site_id"])
        elif customer_id is None:
            raise ValidationError(
                f"a {clean_kind} job needs a hire or a customer",
                code="job_context_required",
            )
        if (
            customer_id is not None
            and fetch_one(conn, "SELECT id FROM customers WHERE id = ?", (customer_id,)) is None
        ):
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if site_id is not None:
            site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
            if customer_id is not None and int(site["customer_id"]) != customer_id:
                raise ValidationError(
                    f"site {site_id} belongs to customer {site['customer_id']}, "
                    f"not customer {customer_id}",
                    code="site_customer_mismatch",
                )
        check_crew_vehicle(
            conn, crew_id, vehicle_id, scheduled_date, clean_kind, clean_start, clean_end
        )
        check_diary_conflicts(
            conn,
            scheduled_date=scheduled_date,
            start_time=clean_start,
            end_time=clean_end,
            crew_id=crew_id,
            vehicle_id=vehicle_id,
        )
        check_job_induction(conn, site_id=site_id, crew_id=crew_id, on_date=scheduled_date)
        cursor = conn.execute(
            "INSERT INTO jobs (reference, kind, hire_id, customer_id, site_id, crew_id,"
            " vehicle_id, scheduled_date, start_time, end_time, permit_required,"
            " rams_required, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                hire_id,
                customer_id,
                site_id,
                crew_id,
                vehicle_id,
                scheduled_date.isoformat(),
                clean_start,
                clean_end,
                1 if permit_required else 0,
                1 if rams_required else 0,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        job_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "jobs", job_id, "JOB")
        db.audit(
            conn,
            actor,
            "job.schedule",
            "job",
            job_id,
            {
                "reference": reference,
                "kind": clean_kind,
                "date": scheduled_date.isoformat(),
                "hire_id": hire_id,
                "crew_id": crew_id,
                "vehicle_id": vehicle_id,
                "permit_required": permit_required,
                "rams_required": rams_required,
            },
        )
        return _job_row(conn, job_id)


def reschedule_job(
    db: Database,
    *,
    actor: str,
    job_id: int,
    scheduled_date: date,
    start_time: str,
    end_time: str,
    crew_id: int | None = None,
    vehicle_id: int | None = None,
) -> Row:
    """Move a scheduled job; conflicts and hire state are re-checked."""
    actor = require_actor(actor)
    clean_start = parse_time(start_time, field="start time")
    clean_end = parse_time(end_time, field="end time")
    require_time_range(clean_start, clean_end)
    with db.transaction() as conn:
        job = _job_row(conn, job_id)
        if job["status"] != "scheduled":
            raise StateError(
                f"job {job['reference']} is {job['status']}; only scheduled "
                "jobs can be rescheduled",
                code="job_transition_invalid",
            )
        _check_hire_for_kind(
            conn, str(job["kind"]), int(job["hire_id"]) if job["hire_id"] else None
        )
        new_crew = crew_id if crew_id is not None else job["crew_id"]
        new_vehicle = vehicle_id if vehicle_id is not None else job["vehicle_id"]
        check_crew_vehicle(
            conn,
            new_crew,
            new_vehicle,
            scheduled_date,
            str(job["kind"]),
            clean_start,
            clean_end,
        )
        check_diary_conflicts(
            conn,
            scheduled_date=scheduled_date,
            start_time=clean_start,
            end_time=clean_end,
            crew_id=new_crew,
            vehicle_id=new_vehicle,
            exclude_job_id=job_id,
        )
        check_job_induction(
            conn,
            site_id=int(job["site_id"]) if job["site_id"] else None,
            crew_id=int(new_crew) if new_crew else None,
            on_date=scheduled_date,
        )
        conn.execute(
            "UPDATE jobs SET scheduled_date = ?, start_time = ?, end_time = ?,"
            " crew_id = ?, vehicle_id = ? WHERE id = ?",
            (scheduled_date.isoformat(), clean_start, clean_end, new_crew, new_vehicle, job_id),
        )
        db.audit(
            conn,
            actor,
            "job.reschedule",
            "job",
            job_id,
            {
                "reference": job["reference"],
                "from": f"{job['scheduled_date']} {job['start_time']}-{job['end_time']}",
                "to": f"{scheduled_date.isoformat()} {clean_start}-{clean_end}",
            },
        )
        return _job_row(conn, job_id)


def _check_job_transition(job: Row, target: str) -> None:
    if target not in JOB_TRANSITIONS[str(job["status"])]:
        raise StateError(
            f"job {job['reference']} is {job['status']} and cannot become {target}",
            code="job_transition_invalid",
        )


def start_job(db: Database, *, actor: str, job_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        job = _job_row(conn, job_id)
        _check_job_transition(job, "in_progress")
        if str(job["kind"]) in ("erect", "deliver", "collect"):
            check_tag_gate(conn, job["hire_id"])
        check_job_permit(conn, job)
        check_job_rams(conn, job)
        conn.execute(
            "UPDATE jobs SET status = 'in_progress', started_at = ? WHERE id = ?",
            (db.now_iso(), job_id),
        )
        db.audit(
            conn,
            actor,
            "job.start",
            "job",
            job_id,
            {"reference": job["reference"], "from": job["status"], "to": "in_progress"},
        )
        return _job_row(conn, job_id)


def cancel_job(db: Database, *, actor: str, job_id: int, reason: str | None = None) -> Row:
    actor = require_actor(actor)
    clean_reason = optional_text(reason, field="cancel reason")
    with db.transaction() as conn:
        job = _job_row(conn, job_id)
        _check_job_transition(job, "cancelled")
        conn.execute(
            "UPDATE jobs SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, job_id),
        )
        db.audit(
            conn,
            actor,
            "job.cancel",
            "job",
            job_id,
            {
                "reference": job["reference"],
                "from": job["status"],
                "to": "cancelled",
                "reason": clean_reason,
            },
        )
        return _job_row(conn, job_id)


def complete_job(
    db: Database,
    *,
    actor: str,
    job_id: int,
    inspection_result: str | None = None,
    inspection_defects: Sequence[tuple[str, str]] = (),
    inspection_notes: str | None = None,
    inspection_next_due: date | None = None,
    inspection_override_reason: str | None = None,
    inspected_on: date | None = None,
) -> Row:
    """Complete an in-progress job.

    For an ``inspect`` job, passing ``inspection_result`` records the
    statutory inspection (with any defects) in the same transaction, so
    the diary and the inspection record agree. Recording an inspection
    against any other kind is refused.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        job = _job_row(conn, job_id)
        _check_job_transition(job, "completed")
        inspection: Row | None = None
        if inspection_result is not None:
            if job["kind"] != "inspect":
                raise ValidationError(
                    f"job {job['reference']} is a {job['kind']} job; only inspect "
                    "jobs record an inspection",
                    code="job_inspection_kind_invalid",
                )
            from standfast.inspections import record_inspection

            inspection = record_inspection(
                db,
                actor=actor,
                hire_id=int(job["hire_id"]),
                inspected_on=inspected_on or date.today(),
                result=inspection_result,
                defects=inspection_defects,
                next_due_date=inspection_next_due,
                override_reason=inspection_override_reason,
                notes=inspection_notes,
                job_id=job_id,
            )
        conn.execute(
            "UPDATE jobs SET status = 'completed', completed_at = ? WHERE id = ?",
            (db.now_iso(), job_id),
        )
        db.audit(
            conn,
            actor,
            "job.complete",
            "job",
            job_id,
            {
                "reference": job["reference"],
                "from": job["status"],
                "to": "completed",
                "inspection_id": inspection["id"] if inspection else None,
            },
        )
        completed = _job_row(conn, job_id)
    if inspection is not None:
        completed["inspection"] = inspection
    return completed
