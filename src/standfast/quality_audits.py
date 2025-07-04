"""Internal quality audits: schedule, findings, corrective actions.

The lifecycle is deliberately staged. An audit is scheduled
against exactly one scope (yard, site, customer or a named
process), started, and completed when the fieldwork is done.
Findings are raised while it is in progress, each with a
severity and, where the evidence already exists, a link to the
incident or inspection defect behind it. Corrective actions
hang off findings: the owner completes, a different person
verifies, and only then can the finding close. Closing the
audit itself is segregated from whoever completed it, and is
refused while any finding is still open or any action is
unverified -- an audit that closes over live actions is a
filing exercise, not assurance.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

AUDIT_STATUSES = ("scheduled", "in_progress", "completed", "closed", "cancelled")
SCOPE_KINDS = ("yard", "site", "customer", "process")
SEVERITIES = ("observation", "minor", "major", "critical")
FINDING_STATUSES = ("open", "actioned", "closed", "accepted")
ACTION_STATUSES = ("open", "completed", "verified", "cancelled")
LIVE_AUDIT_STATUSES = ("scheduled", "in_progress", "completed")

_AUDIT_SELECT = (
    "SELECT a.*, y.name AS yard_name, s.name AS site_name,"
    " c.name AS customer_name,"
    " (SELECT COUNT(*) FROM quality_audit_findings f WHERE f.audit_id = a.id)"
    "  AS finding_count,"
    " (SELECT COUNT(*) FROM quality_audit_findings f WHERE f.audit_id = a.id"
    "   AND f.status IN ('open', 'actioned')) AS open_finding_count"
    " FROM quality_audits a"
    " LEFT JOIN yards y ON y.id = a.yard_id"
    " LEFT JOIN sites s ON s.id = a.site_id"
    " LEFT JOIN customers c ON c.id = a.customer_id"
)

FINDING_SELECT = (
    "SELECT f.*, a.reference AS audit_reference"
    " FROM quality_audit_findings f"
    " JOIN quality_audits a ON a.id = f.audit_id"
)


def audit_row(conn: sqlite3.Connection, audit_id: int) -> Row:
    return require_row(
        conn,
        _AUDIT_SELECT + " WHERE a.id = ?",
        (audit_id,),
        f"quality audit {audit_id} does not exist",
        code="quality_audit_not_found",
    )


def finding_row(conn: sqlite3.Connection, finding_id: int) -> Row:
    return require_row(
        conn,
        FINDING_SELECT + " WHERE f.id = ?",
        (finding_id,),
        f"audit finding {finding_id} does not exist",
        code="audit_finding_not_found",
    )


def action_row(conn: sqlite3.Connection, action_id: int) -> Row:
    return require_row(
        conn,
        "SELECT ca.*, f.reference AS finding_reference, f.audit_id"
        " FROM quality_corrective_actions ca"
        " JOIN quality_audit_findings f ON f.id = ca.finding_id"
        " WHERE ca.id = ?",
        (action_id,),
        f"corrective action {action_id} does not exist",
        code="corrective_action_not_found",
    )


def schedule_audit(
    db: Database,
    *,
    actor: str,
    title: str,
    scope_kind: str,
    auditor: str,
    scheduled_on: date,
    due_on: date,
    yard_id: int | None = None,
    site_id: int | None = None,
    customer_id: int | None = None,
    process_name: str | None = None,
    notes: str | None = None,
) -> Row:
    """Schedule an audit against exactly one scope."""
    actor = require_actor(actor)
    clean_title = require_text(title, field="audit title")
    clean_scope = require_choice(scope_kind, SCOPE_KINDS, field="audit scope")
    clean_auditor = require_text(auditor, field="auditor")
    clean_process = optional_text(process_name, field="process name")
    if due_on < scheduled_on:
        raise ValidationError(
            f"due date {due_on.isoformat()} is before the scheduled date"
            f" {scheduled_on.isoformat()}",
            code="quality_audit_dates_invalid",
        )
    links = {
        "yard": yard_id,
        "site": site_id,
        "customer": customer_id,
        "process": clean_process,
    }
    for kind, value in links.items():
        if kind == clean_scope and value is None:
            raise ValidationError(
                f"a {clean_scope} audit needs its {clean_scope} named",
                code="quality_audit_scope_required",
            )
        if kind != clean_scope and value is not None:
            raise ValidationError(
                f"a {clean_scope} audit cannot also name a {kind}",
                code="quality_audit_scope_conflict",
            )
    with db.transaction() as conn:
        for table, value, label in (
            ("yards", yard_id, "yard"),
            ("sites", site_id, "site"),
            ("customers", customer_id, "customer"),
        ):
            if value is not None:
                require_row(
                    conn,
                    f"SELECT id FROM {table} WHERE id = ?",  # noqa: S608 - closed table names
                    (value,),
                    f"{label} {value} does not exist",
                    code=f"{label}_not_found",
                )
        cursor = conn.execute(
            "INSERT INTO quality_audits (reference, title, scope_kind, yard_id,"
            " site_id, customer_id, process_name, auditor, scheduled_on, due_on,"
            " notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_title,
                clean_scope,
                yard_id,
                site_id,
                customer_id,
                clean_process,
                clean_auditor,
                scheduled_on.isoformat(),
                due_on.isoformat(),
                optional_text(notes, field="audit notes"),
                actor,
                db.now_iso(),
            ),
        )
        audit_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "quality_audits", audit_id, "QA")
        db.audit(
            conn,
            actor,
            "quality_audit.schedule",
            "quality_audit",
            audit_id,
            {"reference": reference, "scope_kind": clean_scope, "auditor": clean_auditor},
        )
        return audit_row(conn, audit_id)


def get_audit(db: Database, audit_id: int) -> Row:
    with db.read() as conn:
        audit = audit_row(conn, audit_id)
        findings = fetch_all(
            conn,
            FINDING_SELECT + " WHERE f.audit_id = ? ORDER BY f.id",
            (audit_id,),
        )
        for finding in findings:
            finding["actions"] = fetch_all(
                conn,
                "SELECT * FROM quality_corrective_actions WHERE finding_id = ? ORDER BY id",
                (finding["id"],),
            )
        audit["findings"] = findings
    return audit


def list_audits(
    db: Database,
    *,
    status: str | None = None,
    scope_kind: str | None = None,
    auditor: str | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, AUDIT_STATUSES, field="audit status")
    if scope_kind is not None:
        require_choice(scope_kind, SCOPE_KINDS, field="audit scope")
    return filtered_rows(
        db,
        _AUDIT_SELECT,
        filters={
            "a.status = ?": status,
            "a.scope_kind = ?": scope_kind,
            "a.auditor = ?": auditor,
        },
        suffix=" ORDER BY a.due_on, a.id",
    )


def start_audit(db: Database, *, actor: str, audit_id: int, started_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("scheduled",),
            f"audit {audit['reference']} is {audit['status']}; only scheduled audits can start",
            code="quality_audit_transition_invalid",
        )
        if started_on.isoformat() < str(audit["scheduled_on"]):
            raise ValidationError(
                f"start date {started_on.isoformat()} is before the scheduled"
                f" date {audit['scheduled_on']}",
                code="quality_audit_start_early",
            )
        conn.execute(
            "UPDATE quality_audits SET status = 'in_progress', started_on = ?,"
            " started_by = ? WHERE id = ?",
            (started_on.isoformat(), actor, audit_id),
        )
        db.audit(conn, actor, "quality_audit.start", "quality_audit", audit_id)
        return audit_row(conn, audit_id)


def complete_audit(db: Database, *, actor: str, audit_id: int, completed_on: date) -> Row:
    """Fieldwork done; findings and actions may still be live."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("in_progress",),
            f"audit {audit['reference']} is {audit['status']}; only in-progress audits complete",
            code="quality_audit_transition_invalid",
        )
        if completed_on.isoformat() < str(audit["started_on"]):
            raise ValidationError(
                f"completion date {completed_on.isoformat()} is before the"
                f" start date {audit['started_on']}",
                code="quality_audit_complete_early",
            )
        conn.execute(
            "UPDATE quality_audits SET status = 'completed', completed_on = ?,"
            " completed_by = ? WHERE id = ?",
            (completed_on.isoformat(), actor, audit_id),
        )
        db.audit(conn, actor, "quality_audit.complete", "quality_audit", audit_id)
        return audit_row(conn, audit_id)


def close_audit(
    db: Database,
    *,
    actor: str,
    audit_id: int,
    closed_on: date,
    closure_notes: str | None = None,
) -> Row:
    """Close a completed audit, segregated from its completer."""
    actor = require_actor(actor)
    clean_notes = optional_text(closure_notes, field="closure notes")
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("completed",),
            f"audit {audit['reference']} is {audit['status']}; only completed audits close",
            code="quality_audit_transition_invalid",
        )
        if actor == str(audit["completed_by"]):
            raise ConflictError(
                f"{actor} completed audit {audit['reference']} and cannot close"
                " it; closure is segregated",
                code="quality_audit_closure_segregated",
            )
        if closed_on.isoformat() < str(audit["completed_on"]):
            raise ValidationError(
                f"closure date {closed_on.isoformat()} is before the completion"
                f" date {audit['completed_on']}",
                code="quality_audit_close_early",
            )
        open_findings = int(audit["open_finding_count"])
        if open_findings:
            raise StateError(
                f"audit {audit['reference']} has {open_findings} open"
                " finding(s); close or accept them first",
                code="quality_audit_findings_open",
            )
        conn.execute(
            "UPDATE quality_audits SET status = 'closed', closed_on = ?,"
            " closed_by = ?, closure_notes = ? WHERE id = ?",
            (closed_on.isoformat(), actor, clean_notes, audit_id),
        )
        db.audit(conn, actor, "quality_audit.close", "quality_audit", audit_id)
        return audit_row(conn, audit_id)


def cancel_audit(db: Database, *, actor: str, audit_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            LIVE_AUDIT_STATUSES,
            f"audit {audit['reference']} is {audit['status']} and cannot be cancelled",
            code="quality_audit_transition_invalid",
        )
        conn.execute(
            "UPDATE quality_audits SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, audit_id),
        )
        db.audit(
            conn,
            actor,
            "quality_audit.cancel",
            "quality_audit",
            audit_id,
            {"reason": clean_reason},
        )
        return audit_row(conn, audit_id)
