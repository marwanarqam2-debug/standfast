"""Yard safety audits: checklist walk, hazards, segregated actions.

Lifecycle: scheduled -> in_progress -> completed, or cancelled
from scheduled/in_progress with a reason. Items are answered
while in progress; completion refuses while any item is still
pending, and stores the score (pass over pass-plus-fail, basis
points, ``None`` when nothing was pass/fail) so later action
verification cannot rewrite history.

A fail must name its hazard. It may carry one corrective action
(owner + due date); the owner completes it, a different person
verifies, and the auditor cannot verify their own audit's
actions -- the person who found the hazard is not the person who
signs it away.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import StateError, ValidationError
from standfast.money import basis_points
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_not_before,
    require_segregated,
    require_status,
    require_text,
)
from standfast.yards import require_active_yard

AUDIT_STATUSES = ("scheduled", "in_progress", "completed", "cancelled")
SEVERITIES = ("observation", "minor", "major", "critical")
OUTCOMES = ("pass", "fail", "na")
ACTION_STATUSES = ("none", "open", "completed", "verified")

# The standard walk: (area, check, default severity). Stated once
# so every yard is walked the same way; custom items can be added
# per audit without changing the standard.
STANDARD_CHECKLIST: tuple[tuple[str, str, str], ...] = (
    ("housekeeping", "Walkways and work areas clear of trip hazards", "minor"),
    ("stacking", "Component stacks stable, within height limits, no leaning bundles", "major"),
    ("racking", "Racking undamaged, load notices displayed, no overloaded bays", "major"),
    ("forklift_routes", "Forklift routes marked and separated from pedestrian routes", "major"),
    ("pedestrian_routes", "Pedestrian routes clear, crossings marked, barriers intact", "minor"),
    ("loading", "Loading area level, exclusion zone marked, banksman procedure followed", "major"),
    (
        "quarantine",
        "Quarantine area segregated and labelled, damaged kit not in serviceable stock",
        "major",
    ),
    ("fire_exits", "Fire exits and assembly point clear and signed", "critical"),
    ("lighting", "Yard lighting working, no dark working areas", "minor"),
    ("signage", "Safety signage present, legible and current", "observation"),
)

_AUDIT_SELECT = (
    "SELECT a.*, y.name AS yard_name,"
    " (SELECT COUNT(*) FROM yard_audit_items i WHERE i.audit_id = a.id) AS item_count,"
    " (SELECT COUNT(*) FROM yard_audit_items i WHERE i.audit_id = a.id"
    "   AND i.outcome = 'pending') AS pending_count,"
    " (SELECT COUNT(*) FROM yard_audit_items i WHERE i.audit_id = a.id"
    "   AND i.outcome = 'fail') AS fail_count,"
    " (SELECT COUNT(*) FROM yard_audit_items i WHERE i.audit_id = a.id"
    "   AND i.action_status IN ('open', 'completed')) AS open_action_count"
    " FROM yard_audits a JOIN yards y ON y.id = a.yard_id"
)
_ITEM_SELECT = (
    "SELECT i.*, a.reference AS audit_reference, a.auditor AS auditor,"
    " y.name AS yard_name"
    " FROM yard_audit_items i JOIN yard_audits a ON a.id = i.audit_id"
    " JOIN yards y ON y.id = a.yard_id"
)


def audit_row(conn: sqlite3.Connection, audit_id: int) -> Row:
    return require_row(
        conn,
        _AUDIT_SELECT + " WHERE a.id = ?",
        (audit_id,),
        f"yard audit {audit_id} does not exist",
        code="yard_audit_not_found",
    )


def item_row(conn: sqlite3.Connection, item_id: int) -> Row:
    return require_row(
        conn,
        _ITEM_SELECT + " WHERE i.id = ?",
        (item_id,),
        f"yard audit item {item_id} does not exist",
        code="yard_audit_item_not_found",
    )


def score_bp(items: list[Row]) -> int | None:
    """Pass over pass-plus-fail; NA excluded, None when no base."""
    passed = sum(1 for item in items if item["outcome"] == "pass")
    failed = sum(1 for item in items if item["outcome"] == "fail")
    return basis_points(passed, passed + failed)


def schedule_audit(
    db: Database,
    *,
    actor: str,
    yard_id: int,
    auditor: str,
    scheduled_on: date,
    standard_checklist: bool = True,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_auditor = require_text(auditor, field="auditor", max_length=100)
    with db.transaction() as conn:
        yard = require_active_yard(conn, yard_id)
        cursor = conn.execute(
            "INSERT INTO yard_audits (reference, yard_id, auditor, scheduled_on,"
            " notes, created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                yard_id,
                clean_auditor,
                scheduled_on.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        audit_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "yard_audits", audit_id, "YA")
        if standard_checklist:
            for area, check_text, severity in STANDARD_CHECKLIST:
                conn.execute(
                    "INSERT INTO yard_audit_items (audit_id, area, check_text, severity,"
                    " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (audit_id, area, check_text, severity, actor, db.now_iso()),
                )
        db.audit(
            conn,
            actor,
            "yard_audit.schedule",
            "yard_audit",
            audit_id,
            {
                "reference": reference,
                "yard": yard["name"],
                "auditor": clean_auditor,
                "scheduled_on": scheduled_on.isoformat(),
                "standard_checklist": standard_checklist,
            },
        )
        return audit_row(conn, audit_id)


def get_audit(db: Database, audit_id: int) -> Row:
    with db.read() as conn:
        row = audit_row(conn, audit_id)
        row["items"] = fetch_all(
            conn, _ITEM_SELECT + " WHERE i.audit_id = ? ORDER BY i.id", (audit_id,)
        )
        row["live_score_bp"] = score_bp(row["items"])
        return row


def list_audits(
    db: Database, *, yard_id: int | None = None, status: str | None = None
) -> list[Row]:
    clean_status = (
        require_choice(status, AUDIT_STATUSES, field="audit status") if status is not None else None
    )
    with db.read() as conn:
        return fetch_all(
            conn,
            _AUDIT_SELECT + " WHERE (? IS NULL OR a.yard_id = ?) AND (? IS NULL OR a.status = ?)"
            " ORDER BY a.scheduled_on DESC, a.id DESC",
            (yard_id, yard_id, clean_status, clean_status),
        )


def start_audit(db: Database, *, actor: str, audit_id: int, started_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("scheduled",),
            f"yard audit {audit['reference']} is {audit['status']}; only a scheduled"
            " audit can start",
            code="yard_audit_transition_invalid",
        )
        conn.execute(
            "UPDATE yard_audits SET status = 'in_progress', started_on = ?,"
            " started_by = ? WHERE id = ?",
            (started_on.isoformat(), actor, audit_id),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.start",
            "yard_audit",
            audit_id,
            {"reference": audit["reference"], "started_on": started_on.isoformat()},
        )
        return audit_row(conn, audit_id)


def add_item(
    db: Database,
    *,
    actor: str,
    audit_id: int,
    area: str,
    check_text: str,
    severity: str = "minor",
) -> Row:
    actor = require_actor(actor)
    clean_area = require_text(area, field="area", max_length=100)
    clean_check = require_text(check_text, field="check", max_length=300)
    clean_severity = require_choice(severity, SEVERITIES, field="severity")
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("scheduled", "in_progress"),
            f"yard audit {audit['reference']} is {audit['status']}; items are closed",
            code="yard_audit_transition_invalid",
        )
        cursor = conn.execute(
            "INSERT INTO yard_audit_items (audit_id, area, check_text, severity,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (audit_id, clean_area, clean_check, clean_severity, actor, db.now_iso()),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "yard_audit.item_add",
            "yard_audit_item",
            item_id,
            {"reference": audit["reference"], "area": clean_area},
        )
        return item_row(conn, item_id)


def answer_item(
    db: Database,
    *,
    actor: str,
    item_id: int,
    outcome: str,
    hazard: str | None = None,
    action_owner: str | None = None,
    action_due_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Answer one checklist item while the audit is in progress.

    A fail must name the hazard; an action needs both owner and
    due date or neither. Re-answering replaces the outcome (the
    audit trail keeps both answers) but refuses once an action
    has been completed or verified -- evidence already acted on
    is not rewritten.
    """
    actor = require_actor(actor)
    clean_outcome = require_choice(outcome, OUTCOMES, field="outcome")
    clean_hazard = optional_text(hazard, field="hazard")
    clean_owner = optional_text(action_owner, field="action owner", max_length=100)
    if clean_outcome == "fail" and clean_hazard is None:
        raise ValidationError(
            "a failed check must name the hazard", code="yard_audit_hazard_required"
        )
    if (clean_owner is None) != (action_due_on is None):
        raise ValidationError(
            "an action needs both an owner and a due date, or neither",
            code="yard_audit_action_incomplete",
        )
    if clean_outcome != "fail" and clean_owner is not None:
        raise ValidationError(
            "only a failed check carries a corrective action",
            code="yard_audit_action_on_pass",
        )
    with db.transaction() as conn:
        item = item_row(conn, item_id)
        audit = audit_row(conn, int(item["audit_id"]))
        require_status(
            audit,
            ("in_progress",),
            f"yard audit {audit['reference']} is {audit['status']};"
            " items are answered while in progress",
            code="yard_audit_transition_invalid",
        )
        if item["action_status"] in ("completed", "verified"):
            raise StateError(
                f"item {item_id} already has a {item['action_status']} action;"
                " its answer is evidence and cannot be rewritten",
                code="yard_audit_item_locked",
            )
        conn.execute(
            "UPDATE yard_audit_items SET outcome = ?, hazard = ?, action_owner = ?,"
            " action_due_on = ?, action_status = ?, notes = ? WHERE id = ?",
            (
                clean_outcome,
                clean_hazard if clean_outcome == "fail" else None,
                clean_owner,
                action_due_on.isoformat() if action_due_on else None,
                "open" if clean_owner else "none",
                optional_text(notes, field="notes"),
                item_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.item_answer",
            "yard_audit_item",
            item_id,
            {
                "reference": audit["reference"],
                "area": item["area"],
                "outcome": clean_outcome,
                "previous_outcome": item["outcome"],
            },
        )
        return item_row(conn, item_id)


def complete_action(db: Database, *, actor: str, item_id: int, completed_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        item = item_row(conn, item_id)
        if item["action_status"] != "open":
            raise StateError(
                f"item {item_id} action is {item['action_status']};"
                " only an open action can be completed",
                code="yard_audit_action_transition_invalid",
            )
        conn.execute(
            "UPDATE yard_audit_items SET action_status = 'completed',"
            " action_completed_by = ?, action_completed_on = ? WHERE id = ?",
            (actor, completed_on.isoformat(), item_id),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.action_complete",
            "yard_audit_item",
            item_id,
            {"reference": item["audit_reference"], "area": item["area"]},
        )
        return item_row(conn, item_id)


def verify_action(db: Database, *, actor: str, item_id: int, verified_on: date) -> Row:
    """Verify a completed action; segregated twice over.

    The verifier is neither the person who completed the action
    nor the auditor who found the hazard.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        item = item_row(conn, item_id)
        if item["action_status"] != "completed":
            raise StateError(
                f"item {item_id} action is {item['action_status']};"
                " only a completed action can be verified",
                code="yard_audit_action_transition_invalid",
            )
        require_segregated(
            actor,
            item["action_completed_by"],
            f"{actor} completed this action and cannot verify it",
            code="yard_audit_verify_segregated",
        )
        require_segregated(
            actor,
            item["auditor"],
            f"{actor} audited {item['audit_reference']} and cannot verify"
            " its actions; verification is segregated from the auditor",
            code="yard_audit_verify_segregated",
        )
        require_date_not_before(
            verified_on,
            item["action_completed_on"],
            f"verification {verified_on.isoformat()} is before completion"
            f" {item['action_completed_on']}",
            code="yard_audit_verify_before_complete",
        )
        conn.execute(
            "UPDATE yard_audit_items SET action_status = 'verified',"
            " action_verified_by = ?, action_verified_on = ? WHERE id = ?",
            (actor, verified_on.isoformat(), item_id),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.action_verify",
            "yard_audit_item",
            item_id,
            {"reference": item["audit_reference"], "area": item["area"]},
        )
        return item_row(conn, item_id)


def complete_audit(db: Database, *, actor: str, audit_id: int, completed_on: date) -> Row:
    """Complete the walk; every item answered, score frozen."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("in_progress",),
            f"yard audit {audit['reference']} is {audit['status']};"
            " only an in-progress audit can complete",
            code="yard_audit_transition_invalid",
        )
        require_date_not_before(
            completed_on,
            audit["started_on"],
            f"completion {completed_on.isoformat()} is before start {audit['started_on']}",
            code="yard_audit_complete_before_start",
        )
        items = fetch_all(
            conn, "SELECT * FROM yard_audit_items WHERE audit_id = ? ORDER BY id", (audit_id,)
        )
        pending = [item for item in items if item["outcome"] == "pending"]
        if pending:
            areas = ", ".join(str(item["area"]) for item in pending)
            raise StateError(
                f"yard audit {audit['reference']} has {len(pending)} unanswered item(s): {areas}",
                code="yard_audit_items_pending",
            )
        if not items:
            raise StateError(
                f"yard audit {audit['reference']} has no checklist items;"
                " an empty walk scores nothing",
                code="yard_audit_no_items",
            )
        score = score_bp(items)
        conn.execute(
            "UPDATE yard_audits SET status = 'completed', completed_on = ?,"
            " completed_by = ?, score_bp = ? WHERE id = ?",
            (completed_on.isoformat(), actor, score, audit_id),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.complete",
            "yard_audit",
            audit_id,
            {"reference": audit["reference"], "score_bp": score},
        )
        return audit_row(conn, audit_id)


def cancel_audit(db: Database, *, actor: str, audit_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        audit = audit_row(conn, audit_id)
        require_status(
            audit,
            ("scheduled", "in_progress"),
            f"yard audit {audit['reference']} is {audit['status']} and cannot be cancelled",
            code="yard_audit_transition_invalid",
        )
        conn.execute(
            "UPDATE yard_audits SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, audit_id),
        )
        db.audit(
            conn,
            actor,
            "yard_audit.cancel",
            "yard_audit",
            audit_id,
            {"reference": audit["reference"], "reason": clean_reason},
        )
        return audit_row(conn, audit_id)


def open_actions(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Unverified actions oldest due first, with overdue flagged."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _ITEM_SELECT + " WHERE i.action_status IN ('open', 'completed')"
            " ORDER BY i.action_due_on, i.id",
        )
    for row in rows:
        due = date.fromisoformat(str(row["action_due_on"]))
        row["days_overdue"] = max(0, (effective - due).days)
        row["overdue"] = due < effective
    return rows


def overdue_action_count(conn: sqlite3.Connection, *, as_of: date) -> int:
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM yard_audit_items"
        " WHERE action_status IN ('open', 'completed') AND action_due_on < ?",
        (as_of.isoformat(),),
    )
    return int(row["n"]) if row else 0
