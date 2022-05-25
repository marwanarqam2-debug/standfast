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

Completing an ``inspect`` job may record the inspection in the same
transaction (see :mod:`standfast.inspections`), so the diary and the
statutory record can never disagree about whether the visit happened.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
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
    row = fetch_one(conn, JOB_SELECT + " WHERE j.id = ?", (job_id,))
    if row is None:
        raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
    return row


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


def check_crew_vehicle(
    conn: sqlite3.Connection,
    crew_id: int | None,
    vehicle_id: int | None,
    scheduled_date: date | None = None,
    job_kind: str | None = None,
) -> None:
    """Crew and vehicle exist, are in service, and may legally go out.

    With ``scheduled_date`` given, a vehicle past a safety-critical
    maintenance due date is refused for that date (see
    :func:`standfast.maintenance.check_vehicle_maintenance`). With
    ``job_kind`` and a date, the crew must also be certification-
    eligible for that kind on that date.
    """
    if crew_id is not None:
        crew = fetch_one(conn, "SELECT * FROM crews WHERE id = ?", (crew_id,))
        if crew is None:
            raise NotFoundError(f"crew {crew_id} does not exist", code="crew_not_found")
        if crew["status"] != "active":
            raise ConflictError(
                f"crew {crew['name']!r} is inactive and cannot take jobs",
                code="crew_inactive",
            )
        if job_kind is not None and scheduled_date is not None:
            from standfast.eligibility import check_crew_eligibility

            check_crew_eligibility(conn, crew_id, job_kind, scheduled_date)
    if vehicle_id is not None:
        vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
        if vehicle is None:
            raise NotFoundError(f"vehicle {vehicle_id} does not exist", code="vehicle_not_found")
        if vehicle["status"] != "active":
            raise ConflictError(
                f"vehicle {vehicle['registration']} is {vehicle['status']} and cannot take jobs",
                code="vehicle_not_active",
            )
        if scheduled_date is not None:
            from standfast.maintenance import check_vehicle_maintenance

            check_vehicle_maintenance(conn, vehicle_id, scheduled_date)


def check_diary_conflicts(
    conn: sqlite3.Connection,
    *,
    scheduled_date: date,
    start_time: str,
    end_time: str,
    crew_id: int | None,
    vehicle_id: int | None,
    exclude_job_id: int | None = None,
) -> None:
    """Refuse diary overlaps for the same crew or vehicle on the same date.

    Two jobs overlap when each starts before the other ends; a job ending
    at 12:00 and another starting at 12:00 do not overlap. Cancelled and
    completed jobs free their slot. Delivery planning reuses this check
    so a vehicle or a driver's crew cannot be promised to a delivery and
    a job at the same time.
    """
    if crew_id is None and vehicle_id is None:
        return
    clashes = fetch_all(
        conn,
        "SELECT id, reference, start_time, end_time, crew_id, vehicle_id FROM jobs"
        " WHERE scheduled_date = ?"
        " AND status IN ('scheduled', 'in_progress')"
        " AND start_time < ? AND ? < end_time"
        " AND ((? IS NOT NULL AND crew_id = ?) OR (? IS NOT NULL AND vehicle_id = ?))"
        " AND (? IS NULL OR id != ?) ORDER BY start_time, id",
        (
            scheduled_date.isoformat(),
            end_time,
            start_time,
            crew_id,
            crew_id,
            vehicle_id,
            vehicle_id,
            exclude_job_id,
            exclude_job_id,
        ),
    )
    for clash in clashes:
        if crew_id is not None and clash["crew_id"] == crew_id:
            label, code = "crew", "crew_conflict"
            value: int | None = crew_id
        else:
            label, code = "vehicle", "vehicle_conflict"
            value = vehicle_id
        raise ConflictError(
            f"{label} {value} is already booked on {clash['reference']} "
            f"({clash['start_time']}-{clash['end_time']}) on "
            f"{scheduled_date.isoformat()}",
            code=code,
        )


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
        check_crew_vehicle(conn, crew_id, vehicle_id, scheduled_date, clean_kind)
        check_diary_conflicts(
            conn,
            scheduled_date=scheduled_date,
            start_time=clean_start,
            end_time=clean_end,
            crew_id=crew_id,
            vehicle_id=vehicle_id,
        )
        cursor = conn.execute(
            "INSERT INTO jobs (reference, kind, hire_id, customer_id, site_id, crew_id,"
            " vehicle_id, scheduled_date, start_time, end_time, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        job_id = int(cursor.lastrowid or 0)
        reference = f"JOB-{job_id:06d}"
        conn.execute("UPDATE jobs SET reference = ? WHERE id = ?", (reference, job_id))
        db.audit(
            conn,
            actor=actor,
            action="job.schedule",
            entity_type="job",
            entity_id=job_id,
            detail={
                "reference": reference,
                "kind": clean_kind,
                "date": scheduled_date.isoformat(),
                "hire_id": hire_id,
                "crew_id": crew_id,
                "vehicle_id": vehicle_id,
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
        check_crew_vehicle(conn, new_crew, new_vehicle, scheduled_date, str(job["kind"]))
        check_diary_conflicts(
            conn,
            scheduled_date=scheduled_date,
            start_time=clean_start,
            end_time=clean_end,
            crew_id=new_crew,
            vehicle_id=new_vehicle,
            exclude_job_id=job_id,
        )
        conn.execute(
            "UPDATE jobs SET scheduled_date = ?, start_time = ?, end_time = ?,"
            " crew_id = ?, vehicle_id = ? WHERE id = ?",
            (scheduled_date.isoformat(), clean_start, clean_end, new_crew, new_vehicle, job_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="job.reschedule",
            entity_type="job",
            entity_id=job_id,
            detail={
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
        conn.execute(
            "UPDATE jobs SET status = 'in_progress', started_at = ? WHERE id = ?",
            (db.now_iso(), job_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="job.start",
            entity_type="job",
            entity_id=job_id,
            detail={"reference": job["reference"], "from": job["status"], "to": "in_progress"},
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
            actor=actor,
            action="job.cancel",
            entity_type="job",
            entity_id=job_id,
            detail={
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
            actor=actor,
            action="job.complete",
            entity_type="job",
            entity_id=job_id,
            detail={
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
