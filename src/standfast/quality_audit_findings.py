"""Audit findings and corrective actions.

Split from :mod:`standfast.quality_audits` at the findings
seam: that module owns the audit lifecycle, this one owns what
the fieldwork found and what was done about it. Verification
is segregated from completion, a critical finding cannot be
accepted, and a finding closes only once every action on it
is verified or cancelled.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.quality_audits import (
    FINDING_SELECT,
    FINDING_STATUSES,
    SEVERITIES,
    action_row,
    audit_row,
    finding_row,
)
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)


def add_finding(
    db: Database,
    *,
    actor: str,
    audit_id: int,
    category: str,
    severity: str,
    description: str,
    requirement_ref: str | None = None,
    incident_id: int | None = None,
    defect_id: int | None = None,
) -> Row:
    """Raise a finding while the audit is in progress."""
    actor = require_actor(actor)
    clean_category = require_text(category, field="finding category")
    clean_severity = require_choice(severity, SEVERITIES, field="finding severity")
    clean_description = require_text(description, field="finding description")
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("in_progress",),
            f"audit {audit['reference']} is {audit['status']}; findings are"
            " raised while it is in progress",
            code="quality_audit_transition_invalid",
        )
        if incident_id is not None:
            require_row(
                conn,
                "SELECT id FROM incidents WHERE id = ?",
                (incident_id,),
                f"incident {incident_id} does not exist",
                code="incident_not_found",
            )
        if defect_id is not None:
            require_row(
                conn,
                "SELECT id FROM inspection_defects WHERE id = ?",
                (defect_id,),
                f"inspection defect {defect_id} does not exist",
                code="defect_not_found",
            )
        cursor = conn.execute(
            "INSERT INTO quality_audit_findings (reference, audit_id, category,"
            " severity, description, requirement_ref, incident_id, defect_id,"
            " raised_by, raised_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                audit_id,
                clean_category,
                clean_severity,
                clean_description,
                optional_text(requirement_ref, field="requirement reference"),
                incident_id,
                defect_id,
                actor,
                db.now_iso(),
            ),
        )
        finding_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "quality_audit_findings", finding_id, "QF")
        db.audit(
            conn,
            actor,
            "quality_audit.finding",
            "quality_audit",
            audit_id,
            {"finding_id": finding_id, "reference": reference, "severity": clean_severity},
        )
        return finding_row(conn, finding_id)


def list_findings(
    db: Database,
    *,
    audit_id: int | None = None,
    status: str | None = None,
    severity: str | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, FINDING_STATUSES, field="finding status")
    if severity is not None:
        require_choice(severity, SEVERITIES, field="finding severity")
    return filtered_rows(
        db,
        FINDING_SELECT,
        filters={
            "f.audit_id = ?": audit_id,
            "f.status = ?": status,
            "f.severity = ?": severity,
        },
        suffix=" ORDER BY f.id",
    )


def add_action(
    db: Database,
    *,
    actor: str,
    finding_id: int,
    description: str,
    owner: str,
    due_on: date,
) -> Row:
    """Assign a corrective action; the finding becomes actioned."""
    actor = require_actor(actor)
    clean_description = require_text(description, field="action description")
    clean_owner = require_text(owner, field="action owner")
    with db.transaction() as conn:
        finding = finding_row(conn, finding_id)
        require_status(
            finding,
            ("open", "actioned"),
            f"finding {finding['reference']} is {finding['status']}; actions"
            " attach to live findings",
            code="audit_finding_transition_invalid",
        )
        audit = audit_row(conn, int(finding["audit_id"]))
        if str(audit["status"]) in ("closed", "cancelled"):
            raise StateError(
                f"audit {audit['reference']} is {audit['status']}; its findings"
                " take no new actions",
                code="quality_audit_transition_invalid",
            )
        cursor = conn.execute(
            "INSERT INTO quality_corrective_actions (finding_id, description,"
            " owner, due_on, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (finding_id, clean_description, clean_owner, due_on.isoformat(), actor, db.now_iso()),
        )
        action_id = int(cursor.lastrowid or 0)
        conn.execute(
            "UPDATE quality_audit_findings SET status = 'actioned' WHERE id = ?",
            (finding_id,),
        )
        db.audit(
            conn,
            actor,
            "quality_audit.action",
            "quality_audit",
            int(finding["audit_id"]),
            {"finding_id": finding_id, "action_id": action_id, "owner": clean_owner},
        )
        return action_row(conn, action_id)


def complete_action(
    db: Database,
    *,
    actor: str,
    action_id: int,
    completed_on: date,
    completion_note: str,
) -> Row:
    actor = require_actor(actor)
    clean_note = require_text(completion_note, field="completion note")
    with db.transaction() as conn:
        action = action_row(conn, action_id)
        require_status(
            action,
            ("open",),
            f"corrective action {action_id} is {action['status']}; only open actions complete",
            code="corrective_action_transition_invalid",
        )
        conn.execute(
            "UPDATE quality_corrective_actions SET status = 'completed',"
            " completed_by = ?, completed_on = ?, completion_note = ? WHERE id = ?",
            (actor, completed_on.isoformat(), clean_note, action_id),
        )
        db.audit(
            conn,
            actor,
            "quality_audit.action_complete",
            "quality_audit",
            int(action["audit_id"]),
            {"action_id": action_id},
        )
        return action_row(conn, action_id)


def verify_action(
    db: Database,
    *,
    actor: str,
    action_id: int,
    verified_on: date,
    verification_note: str,
) -> Row:
    """Verify a completed action; never the person who completed it."""
    actor = require_actor(actor)
    clean_note = require_text(verification_note, field="verification note")
    with db.transaction() as conn:
        action = action_row(conn, action_id)
        require_status(
            action,
            ("completed",),
            f"corrective action {action_id} is {action['status']}; only completed actions verify",
            code="corrective_action_transition_invalid",
        )
        if actor == str(action["completed_by"]):
            raise ConflictError(
                f"{actor} completed corrective action {action_id} and cannot"
                " verify it; verification is segregated",
                code="corrective_action_verification_segregated",
            )
        if verified_on.isoformat() < str(action["completed_on"]):
            raise ValidationError(
                f"verification date {verified_on.isoformat()} is before the"
                f" completion date {action['completed_on']}",
                code="corrective_action_verify_early",
            )
        conn.execute(
            "UPDATE quality_corrective_actions SET status = 'verified',"
            " verified_by = ?, verified_on = ?, verification_note = ? WHERE id = ?",
            (actor, verified_on.isoformat(), clean_note, action_id),
        )
        db.audit(
            conn,
            actor,
            "quality_audit.action_verify",
            "quality_audit",
            int(action["audit_id"]),
            {"action_id": action_id},
        )
        return action_row(conn, action_id)


def cancel_action(db: Database, *, actor: str, action_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        action = action_row(conn, action_id)
        require_status(
            action,
            ("open", "completed"),
            f"corrective action {action_id} is {action['status']} and cannot be cancelled",
            code="corrective_action_transition_invalid",
        )
        conn.execute(
            "UPDATE quality_corrective_actions SET status = 'cancelled',"
            " cancel_reason = ? WHERE id = ?",
            (clean_reason, action_id),
        )
        db.audit(
            conn,
            actor,
            "quality_audit.action_cancel",
            "quality_audit",
            int(action["audit_id"]),
            {"action_id": action_id, "reason": clean_reason},
        )
        return action_row(conn, action_id)


def close_finding(
    db: Database,
    *,
    actor: str,
    finding_id: int,
    closed_on: date,
    closure_evidence: str,
    accepted: bool = False,
) -> Row:
    """Close (or accept) a finding once every action is settled.

    Acceptance is for observations the business chooses to live
    with; it still needs evidence stated, and a critical finding
    cannot be accepted -- it must be fixed or the audit stays
    open.
    """
    actor = require_actor(actor)
    clean_evidence = require_text(closure_evidence, field="closure evidence")
    with db.transaction() as conn:
        finding = finding_row(conn, finding_id)
        require_status(
            finding,
            ("open", "actioned"),
            f"finding {finding['reference']} is already {finding['status']}",
            code="audit_finding_transition_invalid",
        )
        if accepted and str(finding["severity"]) == "critical":
            raise ConflictError(
                f"critical finding {finding['reference']} cannot be accepted; it must be corrected",
                code="audit_finding_critical_accept",
            )
        live = fetch_all(
            conn,
            "SELECT id FROM quality_corrective_actions"
            " WHERE finding_id = ? AND status IN ('open', 'completed')",
            (finding_id,),
        )
        if live:
            raise StateError(
                f"finding {finding['reference']} has {len(live)} unverified"
                " corrective action(s); verify or cancel them first",
                code="audit_finding_actions_live",
            )
        status = "accepted" if accepted else "closed"
        conn.execute(
            "UPDATE quality_audit_findings SET status = ?, closed_by = ?,"
            " closed_on = ?, closure_evidence = ? WHERE id = ?",
            (status, actor, closed_on.isoformat(), clean_evidence, finding_id),
        )
        db.audit(
            conn,
            actor,
            f"quality_audit.finding_{status}",
            "quality_audit",
            int(finding["audit_id"]),
            {"finding_id": finding_id},
        )
        return finding_row(conn, finding_id)


def overdue_actions(db: Database, *, as_of: date) -> list[Row]:
    """Open or completed-but-unverified actions past their due date."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ca.*, f.reference AS finding_reference,"
            " f.severity, a.id AS audit_id, a.reference AS audit_reference"
            " FROM quality_corrective_actions ca"
            " JOIN quality_audit_findings f ON f.id = ca.finding_id"
            " JOIN quality_audits a ON a.id = f.audit_id"
            " WHERE ca.status IN ('open', 'completed') AND ca.due_on < ?"
            " ORDER BY ca.due_on, ca.id",
            (as_of.isoformat(),),
        )
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["due_on"]))).days
    return rows
