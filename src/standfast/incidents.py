"""Incidents and corrective actions.

An incident is anything from a near miss (nobody hurt, nothing lost
-- the schema enforces that coherence) through minor and moderate
injuries to major and fatal. It attaches optionally to a hire, site
and/or job, names who reported it and when, and moves
``open -> investigating -> closed``; closing requires a root cause
and no corrective action still open, so an incident cannot be filed
away while its fixes are outstanding.

Corrective actions have an owner and a due date; overdue is derived,
never stored. The rate report counts incidents by severity and month
and, when completed jobs give a crew-hours denominator, expresses
lost-time and all-incident rates per 100,000 crew-hours. The
denominator is stated in the report, and when it is zero the rates
are ``None`` rather than a fabricated number.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.certifications import member_row
from standfast.errors import NotFoundError, ValidationError
from standfast.permits import check_safety_context
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_text,
)

INCIDENT_SEVERITIES = ("near_miss", "minor", "moderate", "major", "fatal")
INCIDENT_STATUSES = ("open", "investigating", "closed")
INCIDENT_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("investigating", "closed"),
    "investigating": ("closed",),
    "closed": (),
}
ACTION_STATUSES = ("open", "done", "cancelled")

INCIDENT_SELECT = (
    "SELECT i.*, h.reference AS hire_reference, s.name AS site_name,"
    " j.reference AS job_reference, m.name AS injured_member_name"
    " FROM incidents i"
    " LEFT JOIN hires h ON h.id = i.hire_id"
    " LEFT JOIN sites s ON s.id = i.site_id"
    " LEFT JOIN jobs j ON j.id = i.job_id"
    " LEFT JOIN crew_members m ON m.id = i.injured_member_id"
)


def incident_row(conn: sqlite3.Connection, incident_id: int) -> Row:
    row = fetch_one(conn, INCIDENT_SELECT + " WHERE i.id = ?", (incident_id,))
    if row is None:
        raise NotFoundError(f"incident {incident_id} does not exist", code="incident_not_found")
    row["lost_time"] = bool(row["lost_time"])
    row["actions"] = fetch_all(
        conn,
        "SELECT * FROM corrective_actions WHERE incident_id = ? ORDER BY due_on, id",
        (incident_id,),
    )
    return row


def record_incident(
    db: Database,
    *,
    actor: str,
    occurred_on: date,
    severity: str,
    description: str,
    reported_by: str,
    reported_on: date | None = None,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    injured_member_id: int | None = None,
    injured_name: str | None = None,
    lost_time: bool = False,
    lost_days: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_severity = require_choice(severity, INCIDENT_SEVERITIES, field="severity")
    clean_description = require_text(description, field="description", max_length=1000)
    clean_reporter = require_text(reported_by, field="reported by", max_length=100)
    when_reported = reported_on or date.today()
    if when_reported < occurred_on:
        raise ValidationError(
            f"reported {when_reported.isoformat()} before it occurred {occurred_on.isoformat()}",
            code="incident_reported_before_occurred",
        )
    require_non_negative_int(lost_days, field="lost days")
    if lost_days and not lost_time:
        raise ValidationError(
            "lost days need lost_time set; a count without the flag is incoherent",
            code="incident_lost_days_without_lost_time",
        )
    clean_injured = optional_text(injured_name, field="injured name", max_length=100)
    if clean_severity == "near_miss" and (
        injured_member_id is not None or clean_injured is not None or lost_time
    ):
        raise ValidationError(
            "a near miss injures nobody and loses no time; record the injury severity instead",
            code="incident_near_miss_incoherent",
        )
    with db.transaction() as conn:
        check_safety_context(conn, hire_id=hire_id, site_id=site_id, job_id=job_id)
        if injured_member_id is not None:
            member_row(conn, injured_member_id)
        cursor = conn.execute(
            "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by,"
            " severity, description, hire_id, site_id, job_id, injured_member_id,"
            " injured_name, lost_time, lost_days, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                occurred_on.isoformat(),
                when_reported.isoformat(),
                clean_reporter,
                clean_severity,
                clean_description,
                hire_id,
                site_id,
                job_id,
                injured_member_id,
                clean_injured,
                1 if lost_time else 0,
                lost_days,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        incident_id = int(cursor.lastrowid or 0)
        reference = f"INC-{incident_id:06d}"
        conn.execute("UPDATE incidents SET reference = ? WHERE id = ?", (reference, incident_id))
        db.audit(
            conn,
            actor=actor,
            action="incident.record",
            entity_type="incident",
            entity_id=incident_id,
            detail={
                "reference": reference,
                "severity": clean_severity,
                "occurred_on": occurred_on.isoformat(),
                "lost_time": lost_time,
                "job_id": job_id,
                "hire_id": hire_id,
            },
        )
        return incident_row(conn, incident_id)


def get_incident(db: Database, incident_id: int) -> Row:
    with db.read() as conn:
        return incident_row(conn, incident_id)


def list_incidents(
    db: Database,
    *,
    severity: str | None = None,
    status: str | None = None,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Row]:
    if severity is not None:
        severity = require_choice(severity, INCIDENT_SEVERITIES, field="severity")
    if status is not None:
        status = require_choice(status, INCIDENT_STATUSES, field="incident status")
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            INCIDENT_SELECT + " WHERE (? IS NULL OR i.severity = ?)"
            " AND (? IS NULL OR i.status = ?)"
            " AND (? IS NULL OR i.hire_id = ?)"
            " AND (? IS NULL OR i.site_id = ?)"
            " AND (? IS NULL OR i.job_id = ?)"
            " AND (? IS NULL OR i.occurred_on >= ?)"
            " AND (? IS NULL OR i.occurred_on <= ?)"
            " ORDER BY i.occurred_on, i.id",
            (
                severity,
                severity,
                status,
                status,
                hire_id,
                hire_id,
                site_id,
                site_id,
                job_id,
                job_id,
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
        return [incident_row(conn, int(row["id"])) for row in rows]
