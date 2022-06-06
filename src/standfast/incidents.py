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
from standfast.errors import NotFoundError, StateError, ValidationError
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


def set_incident_status(
    db: Database,
    *,
    actor: str,
    incident_id: int,
    status: str,
    root_cause: str | None = None,
    closed_on: date | None = None,
) -> Row:
    """Move an incident along open -> investigating -> closed.

    Closing requires a root cause and no corrective action still
    open. Closed is terminal: a recurrence is a new incident linked
    by its description, not a reopened file.
    """
    actor = require_actor(actor)
    clean_status = require_choice(status, INCIDENT_STATUSES, field="incident status")
    with db.transaction() as conn:
        row = incident_row(conn, incident_id)
        if clean_status not in INCIDENT_TRANSITIONS[str(row["status"])]:
            raise StateError(
                f"incident {row['reference']} is {row['status']} and cannot become {clean_status}",
                code="incident_transition_invalid",
            )
        if clean_status == "closed":
            cause = optional_text(root_cause, field="root cause", max_length=1000)
            if cause is None:
                raise ValidationError(
                    "closing an incident requires its root cause (--root-cause)",
                    code="incident_root_cause_required",
                )
            open_actions = [a for a in row["actions"] if a["status"] == "open"]
            if open_actions:
                raise StateError(
                    f"incident {row['reference']} still has "
                    f"{len(open_actions)} open corrective action(s); complete "
                    "or cancel them before closing",
                    code="incident_open_actions",
                )
            when = closed_on or date.today()
            if when < date.fromisoformat(str(row["occurred_on"])):
                raise ValidationError(
                    f"closure {when.isoformat()} is before the incident {row['occurred_on']}",
                    code="incident_closed_before_occurred",
                )
            conn.execute(
                "UPDATE incidents SET status = 'closed', root_cause = ?,"
                " closed_on = ? WHERE id = ?",
                (cause, when.isoformat(), incident_id),
            )
        else:
            conn.execute(
                "UPDATE incidents SET status = ? WHERE id = ?",
                (clean_status, incident_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="incident.status",
            entity_type="incident",
            entity_id=incident_id,
            detail={
                "reference": row["reference"],
                "from": row["status"],
                "to": clean_status,
            },
        )
        return incident_row(conn, incident_id)


def _action_row(conn: sqlite3.Connection, action_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT a.*, i.reference AS incident_reference FROM corrective_actions a"
        " JOIN incidents i ON i.id = a.incident_id WHERE a.id = ?",
        (action_id,),
    )
    if row is None:
        raise NotFoundError(
            f"corrective action {action_id} does not exist",
            code="corrective_action_not_found",
        )
    return row


def add_corrective_action(
    db: Database,
    *,
    actor: str,
    incident_id: int,
    description: str,
    owner: str,
    due_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_description = require_text(description, field="action description")
    clean_owner = require_text(owner, field="action owner", max_length=100)
    with db.transaction() as conn:
        incident = incident_row(conn, incident_id)
        if incident["status"] == "closed":
            raise StateError(
                f"incident {incident['reference']} is closed; corrective "
                "actions belong on an open incident",
                code="incident_closed",
            )
        if due_on < date.fromisoformat(str(incident["occurred_on"])):
            raise ValidationError(
                f"action due {due_on.isoformat()} is before the incident {incident['occurred_on']}",
                code="corrective_action_due_before_incident",
            )
        cursor = conn.execute(
            "INSERT INTO corrective_actions (incident_id, description, owner,"
            " due_on, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (incident_id, clean_description, clean_owner, due_on.isoformat(), actor, db.now_iso()),
        )
        action_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="corrective_action.add",
            entity_type="incident",
            entity_id=incident_id,
            detail={
                "reference": incident["reference"],
                "action_id": action_id,
                "owner": clean_owner,
                "due_on": due_on.isoformat(),
            },
        )
        return _action_row(conn, action_id)


def complete_corrective_action(
    db: Database,
    *,
    actor: str,
    action_id: int,
    completed_on: date | None = None,
    completion_note: str | None = None,
) -> Row:
    actor = require_actor(actor)
    when = completed_on or date.today()
    with db.transaction() as conn:
        row = _action_row(conn, action_id)
        if row["status"] != "open":
            raise StateError(
                f"corrective action {action_id} is {row['status']}",
                code="corrective_action_transition_invalid",
            )
        conn.execute(
            "UPDATE corrective_actions SET status = 'done', completed_on = ?,"
            " completed_by = ?, completion_note = ? WHERE id = ?",
            (
                when.isoformat(),
                actor,
                optional_text(completion_note, field="completion note"),
                action_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="corrective_action.complete",
            entity_type="incident",
            entity_id=int(row["incident_id"]),
            detail={"action_id": action_id, "completed_on": when.isoformat()},
        )
        return _action_row(conn, action_id)


def cancel_corrective_action(db: Database, *, actor: str, action_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        row = _action_row(conn, action_id)
        if row["status"] != "open":
            raise StateError(
                f"corrective action {action_id} is {row['status']}",
                code="corrective_action_transition_invalid",
            )
        conn.execute(
            "UPDATE corrective_actions SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, action_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="corrective_action.cancel",
            entity_type="incident",
            entity_id=int(row["incident_id"]),
            detail={"action_id": action_id, "reason": clean_reason},
        )
        return _action_row(conn, action_id)


def list_corrective_actions(
    db: Database,
    *,
    incident_id: int | None = None,
    owner: str | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    """Actions with derived overdue flag, soonest due first."""
    if status is not None:
        status = require_choice(status, ACTION_STATUSES, field="action status")
    when = as_of or date.today()
    with db.read() as conn:
        if incident_id is not None:
            incident_row(conn, incident_id)
        rows = fetch_all(
            conn,
            "SELECT a.*, i.reference AS incident_reference,"
            " i.severity AS incident_severity FROM corrective_actions a"
            " JOIN incidents i ON i.id = a.incident_id"
            " WHERE (? IS NULL OR a.incident_id = ?)"
            " AND (? IS NULL OR a.owner = ?)"
            " AND (? IS NULL OR a.status = ?)"
            " ORDER BY a.due_on, a.id",
            (incident_id, incident_id, owner, owner, status, status),
        )
    for row in rows:
        due = date.fromisoformat(str(row["due_on"]))
        row["overdue"] = row["status"] == "open" and due < when
        row["days_overdue"] = (when - due).days if row["overdue"] else 0
    return rows


def overdue_corrective_actions(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open actions past their due date, most overdue first."""
    rows = [
        row for row in list_corrective_actions(db, status="open", as_of=as_of) if row["overdue"]
    ]
    return sorted(rows, key=lambda row: -int(row["days_overdue"]))
