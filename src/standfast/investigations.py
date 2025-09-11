"""Incident investigations: evidence, root cause, recommendations.

An investigation is the formal follow-up to an incident, distinct
from the incident record itself: the incident says what happened,
the investigation establishes why and what changes. Evidence is
logged append-only while the investigation is open -- there is no
edit or delete, because an evidence log that can be rewritten
after the fact proves nothing. Concluding requires at least one
evidence item and a root cause in a closed category list, so
root-cause reporting is comparable across incidents instead of
free-text soup. Recommendations either become corrective actions
on the incident (the existing tracked mechanism, not a parallel
one) or are rejected with a reason; sign-off is segregated from
the lead investigator and from whoever concluded, and is refused
while any recommendation is still undecided.

Opening an investigation moves an ``open`` incident to
``investigating`` in the same transaction. Signing off writes
the root cause onto the incident when it does not have one yet,
so the incident can then close through its normal gate; an
existing incident root cause is never overwritten.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError
from standfast.incidents import incident_row
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_date_not_before,
    require_segregated,
    require_status,
    require_text,
)

INVESTIGATION_STATUSES = ("open", "concluded", "signed_off", "cancelled")
ROOT_CAUSE_CATEGORIES = (
    "equipment",
    "procedure",
    "training",
    "supervision",
    "environment",
    "human_factors",
    "design",
    "maintenance",
    "other",
)
EVIDENCE_KINDS = ("photo", "document", "statement", "measurement", "record", "other")
RECOMMENDATION_PRIORITIES = ("low", "medium", "high", "critical")
RECOMMENDATION_STATUSES = ("open", "actioned", "rejected")
LIVE_STATUSES = ("open", "concluded")

_SELECT = (
    "SELECT v.*, i.reference AS incident_reference, i.severity AS incident_severity,"
    " i.status AS incident_status, i.occurred_on AS incident_occurred_on,"
    " (SELECT COUNT(*) FROM investigation_evidence e WHERE e.investigation_id = v.id)"
    "  AS evidence_count,"
    " (SELECT COUNT(*) FROM investigation_recommendations r"
    "   WHERE r.investigation_id = v.id AND r.status = 'open')"
    "  AS open_recommendation_count"
    " FROM incident_investigations v JOIN incidents i ON i.id = v.incident_id"
)


def investigation_row(conn: sqlite3.Connection, investigation_id: int) -> Row:
    row = fetch_one(conn, _SELECT + " WHERE v.id = ?", (investigation_id,))
    if row is None:
        raise NotFoundError(
            f"investigation {investigation_id} does not exist",
            code="investigation_not_found",
        )
    row["evidence"] = fetch_all(
        conn,
        "SELECT * FROM investigation_evidence WHERE investigation_id = ? ORDER BY collected_on, id",
        (investigation_id,),
    )
    row["recommendations"] = fetch_all(
        conn,
        "SELECT r.*, a.status AS corrective_action_status,"
        " a.due_on AS corrective_action_due_on"
        " FROM investigation_recommendations r"
        " LEFT JOIN corrective_actions a ON a.id = r.corrective_action_id"
        " WHERE r.investigation_id = ? ORDER BY r.due_on, r.id",
        (investigation_id,),
    )
    return row


def open_investigation(
    db: Database,
    *,
    actor: str,
    incident_id: int,
    title: str,
    lead_investigator: str,
    opened_on: date,
    due_on: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="investigation title")
    clean_lead = require_text(lead_investigator, field="lead investigator", max_length=100)
    require_date_not_before(
        due_on,
        opened_on.isoformat(),
        f"due date {due_on.isoformat()} is before opened {opened_on.isoformat()}",
        code="investigation_due_before_opened",
    )
    with db.transaction() as conn:
        incident = incident_row(conn, incident_id)
        if incident["status"] == "closed":
            raise StateError(
                f"incident {incident['reference']} is closed; an investigation"
                " belongs on a live incident",
                code="incident_closed",
            )
        require_date_not_before(
            opened_on,
            incident["occurred_on"],
            f"opened {opened_on.isoformat()} before the incident {incident['occurred_on']}",
            code="investigation_opened_before_incident",
        )
        live = fetch_one(
            conn,
            "SELECT reference FROM incident_investigations"
            " WHERE incident_id = ? AND status IN ('open', 'concluded')",
            (incident_id,),
        )
        if live is not None:
            raise ConflictError(
                f"incident {incident['reference']} already has live"
                f" investigation {live['reference']}",
                code="investigation_already_live",
            )
        cursor = conn.execute(
            "INSERT INTO incident_investigations (reference, incident_id, title,"
            " lead_investigator, opened_by, opened_on, due_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                incident_id,
                clean_title,
                clean_lead,
                actor,
                opened_on.isoformat(),
                due_on.isoformat(),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        investigation_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "incident_investigations", investigation_id, "INVG")
        if incident["status"] == "open":
            conn.execute(
                "UPDATE incidents SET status = 'investigating' WHERE id = ?",
                (incident_id,),
            )
        db.audit(
            conn,
            actor,
            "investigation.open",
            "incident_investigation",
            investigation_id,
            {
                "reference": reference,
                "incident_reference": incident["reference"],
                "lead_investigator": clean_lead,
                "due_on": due_on.isoformat(),
            },
        )
        return investigation_row(conn, investigation_id)


def get_investigation(db: Database, investigation_id: int) -> Row:
    with db.read() as conn:
        return investigation_row(conn, investigation_id)


def list_investigations(
    db: Database,
    *,
    status: str | None = None,
    incident_id: int | None = None,
    lead_investigator: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clean_status = choice_or_none(status, INVESTIGATION_STATUSES, field="investigation status")
    when = as_of or date.today()
    with db.read() as conn:
        if incident_id is not None:
            incident_row(conn, incident_id)
        rows = fetch_all(
            conn,
            _SELECT + " WHERE (? IS NULL OR v.status = ?)"
            " AND (? IS NULL OR v.incident_id = ?)"
            " AND (? IS NULL OR v.lead_investigator = ?)"
            " ORDER BY v.due_on, v.id",
            (
                clean_status,
                clean_status,
                incident_id,
                incident_id,
                lead_investigator,
                lead_investigator,
            ),
        )
    for row in rows:
        due = date.fromisoformat(str(row["due_on"]))
        row["overdue"] = row["status"] in LIVE_STATUSES and due < when
        row["days_overdue"] = (when - due).days if row["overdue"] else 0
    return rows


def add_evidence(
    db: Database,
    *,
    actor: str,
    investigation_id: int,
    kind: str,
    description: str,
    collected_by: str,
    collected_on: date,
    reference_path: str | None = None,
) -> Row:
    """Append one evidence item; the log has no edit or delete."""
    actor = require_actor(actor)
    clean_kind = require_choice(kind, EVIDENCE_KINDS, field="evidence kind")
    clean_description = require_text(description, field="evidence description", max_length=1000)
    clean_collector = require_text(collected_by, field="collected by", max_length=100)
    with db.transaction() as conn:
        investigation = investigation_row(conn, investigation_id)
        require_status(
            investigation,
            ("open",),
            f"investigation {investigation['reference']} is"
            f" {investigation['status']}; evidence is logged while open",
            code="investigation_not_open",
        )
        require_date_not_before(
            collected_on,
            investigation["incident_occurred_on"],
            f"evidence collected {collected_on.isoformat()} before the"
            f" incident {investigation['incident_occurred_on']}",
            code="evidence_before_incident",
        )
        cursor = conn.execute(
            "INSERT INTO investigation_evidence (investigation_id, kind,"
            " description, reference_path, collected_by, collected_on, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                investigation_id,
                clean_kind,
                clean_description,
                optional_text(reference_path, field="reference path", max_length=500),
                clean_collector,
                collected_on.isoformat(),
                db.now_iso(),
            ),
        )
        evidence_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "investigation.evidence",
            "incident_investigation",
            investigation_id,
            {"evidence_id": evidence_id, "kind": clean_kind},
        )
        return require_row(
            conn,
            "SELECT * FROM investigation_evidence WHERE id = ?",
            (evidence_id,),
            f"evidence {evidence_id} does not exist",
            code="evidence_not_found",
        )


def conclude_investigation(
    db: Database,
    *,
    actor: str,
    investigation_id: int,
    root_cause_category: str,
    root_cause_detail: str,
    findings_summary: str,
    concluded_on: date,
) -> Row:
    """Record findings and root cause; evidence must exist first."""
    actor = require_actor(actor)
    clean_category = require_choice(
        root_cause_category, ROOT_CAUSE_CATEGORIES, field="root cause category"
    )
    clean_detail = require_text(root_cause_detail, field="root cause detail", max_length=1000)
    clean_findings = require_text(findings_summary, field="findings summary", max_length=2000)
    with db.transaction() as conn:
        investigation = investigation_row(conn, investigation_id)
        require_status(
            investigation,
            ("open",),
            f"investigation {investigation['reference']} is"
            f" {investigation['status']} and cannot be concluded",
            code="investigation_not_open",
        )
        if int(investigation["evidence_count"]) == 0:
            raise StateError(
                f"investigation {investigation['reference']} has no evidence;"
                " conclusions need an evidence log behind them",
                code="investigation_no_evidence",
            )
        require_date_not_before(
            concluded_on,
            investigation["opened_on"],
            f"concluded {concluded_on.isoformat()} before opened {investigation['opened_on']}",
            code="investigation_concluded_before_opened",
        )
        conn.execute(
            "UPDATE incident_investigations SET status = 'concluded',"
            " root_cause_category = ?, root_cause_detail = ?,"
            " findings_summary = ?, concluded_by = ?, concluded_on = ?"
            " WHERE id = ?",
            (
                clean_category,
                clean_detail,
                clean_findings,
                actor,
                concluded_on.isoformat(),
                investigation_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "investigation.conclude",
            "incident_investigation",
            investigation_id,
            {
                "reference": investigation["reference"],
                "root_cause_category": clean_category,
                "evidence_count": int(investigation["evidence_count"]),
            },
        )
        return investigation_row(conn, investigation_id)


def sign_off_investigation(
    db: Database,
    *,
    actor: str,
    investigation_id: int,
    signed_off_on: date,
    signoff_notes: str | None = None,
) -> Row:
    """Segregated sign-off; undecided recommendations block it.

    The signer is neither the lead investigator nor whoever
    concluded. On sign-off the incident gains the root cause if
    it has none yet (never overwritten), so it can close through
    its normal gate.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        investigation = investigation_row(conn, investigation_id)
        require_status(
            investigation,
            ("concluded",),
            f"investigation {investigation['reference']} is"
            f" {investigation['status']}; only a concluded investigation"
            " can be signed off",
            code="investigation_not_concluded",
        )
        require_segregated(
            actor,
            investigation["lead_investigator"],
            "the lead investigator cannot sign off their own investigation",
            code="investigation_signoff_segregation",
        )
        require_segregated(
            actor,
            investigation["concluded_by"],
            "whoever concluded the investigation cannot sign it off",
            code="investigation_signoff_segregation",
        )
        if int(investigation["open_recommendation_count"]) > 0:
            raise StateError(
                f"investigation {investigation['reference']} still has"
                f" {investigation['open_recommendation_count']} undecided"
                " recommendation(s); action or reject each before sign-off",
                code="investigation_open_recommendations",
            )
        require_date_not_before(
            signed_off_on,
            investigation["concluded_on"],
            f"signed off {signed_off_on.isoformat()} before concluded"
            f" {investigation['concluded_on']}",
            code="investigation_signoff_before_concluded",
        )
        conn.execute(
            "UPDATE incident_investigations SET status = 'signed_off',"
            " signed_off_by = ?, signed_off_on = ?, signoff_notes = ?"
            " WHERE id = ?",
            (
                actor,
                signed_off_on.isoformat(),
                optional_text(signoff_notes, field="signoff notes"),
                investigation_id,
            ),
        )
        incident = incident_row(conn, int(investigation["incident_id"]))
        root_cause_written = False
        if not incident["root_cause"]:
            conn.execute(
                "UPDATE incidents SET root_cause = ? WHERE id = ?",
                (
                    f"{investigation['root_cause_category']}: {investigation['root_cause_detail']}",
                    int(investigation["incident_id"]),
                ),
            )
            root_cause_written = True
        db.audit(
            conn,
            actor,
            "investigation.sign_off",
            "incident_investigation",
            investigation_id,
            {
                "reference": investigation["reference"],
                "incident_reference": investigation["incident_reference"],
                "incident_root_cause_written": root_cause_written,
            },
        )
        return investigation_row(conn, investigation_id)


def cancel_investigation(
    db: Database,
    *,
    actor: str,
    investigation_id: int,
    reason: str,
    cancelled_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        investigation = investigation_row(conn, investigation_id)
        require_status(
            investigation,
            LIVE_STATUSES,
            f"investigation {investigation['reference']} is"
            f" {investigation['status']} and cannot be cancelled",
            code="investigation_not_live",
        )
        require_date_not_before(
            cancelled_on,
            investigation["opened_on"],
            f"cancelled {cancelled_on.isoformat()} before opened {investigation['opened_on']}",
            code="investigation_cancelled_before_opened",
        )
        conn.execute(
            "UPDATE incident_investigations SET status = 'cancelled',"
            " cancelled_by = ?, cancelled_on = ?, cancel_reason = ?"
            " WHERE id = ?",
            (actor, cancelled_on.isoformat(), clean_reason, investigation_id),
        )
        db.audit(
            conn,
            actor,
            "investigation.cancel",
            "incident_investigation",
            investigation_id,
            {"reference": investigation["reference"], "reason": clean_reason},
        )
        return investigation_row(conn, investigation_id)


def _recommendation_row(conn: sqlite3.Connection, recommendation_id: int) -> Row:
    return require_row(
        conn,
        "SELECT r.*, v.reference AS investigation_reference,"
        " v.incident_id AS incident_id, i.reference AS incident_reference,"
        " a.status AS corrective_action_status"
        " FROM investigation_recommendations r"
        " JOIN incident_investigations v ON v.id = r.investigation_id"
        " JOIN incidents i ON i.id = v.incident_id"
        " LEFT JOIN corrective_actions a ON a.id = r.corrective_action_id"
        " WHERE r.id = ?",
        (recommendation_id,),
        f"recommendation {recommendation_id} does not exist",
        code="recommendation_not_found",
    )


def add_recommendation(
    db: Database,
    *,
    actor: str,
    investigation_id: int,
    description: str,
    owner: str,
    due_on: date,
    priority: str = "medium",
) -> Row:
    actor = require_actor(actor)
    clean_description = require_text(description, field="recommendation", max_length=1000)
    clean_owner = require_text(owner, field="recommendation owner", max_length=100)
    clean_priority = require_choice(
        priority, RECOMMENDATION_PRIORITIES, field="recommendation priority"
    )
    with db.transaction() as conn:
        investigation = investigation_row(conn, investigation_id)
        require_status(
            investigation,
            LIVE_STATUSES,
            f"investigation {investigation['reference']} is"
            f" {investigation['status']}; recommendations belong on a"
            " live investigation",
            code="investigation_not_live",
        )
        require_date_not_before(
            due_on,
            investigation["incident_occurred_on"],
            f"recommendation due {due_on.isoformat()} before the incident"
            f" {investigation['incident_occurred_on']}",
            code="recommendation_due_before_incident",
        )
        cursor = conn.execute(
            "INSERT INTO investigation_recommendations (investigation_id,"
            " description, priority, owner, due_on, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                investigation_id,
                clean_description,
                clean_priority,
                clean_owner,
                due_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        recommendation_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "investigation.recommendation",
            "incident_investigation",
            investigation_id,
            {
                "recommendation_id": recommendation_id,
                "priority": clean_priority,
                "owner": clean_owner,
                "due_on": due_on.isoformat(),
            },
        )
        return _recommendation_row(conn, recommendation_id)


def convert_recommendation(
    db: Database,
    *,
    actor: str,
    recommendation_id: int,
    actioned_on: date,
) -> Row:
    """Turn a recommendation into a tracked corrective action.

    The action lands on the incident through the same table every
    other corrective action uses, so overdue reporting and the
    incident closure gate see it without special cases. A closed
    incident refuses, exactly as adding an action directly does.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        recommendation = _recommendation_row(conn, recommendation_id)
        require_status(
            recommendation,
            ("open",),
            f"recommendation {recommendation_id} is"
            f" {recommendation['status']} and cannot be actioned",
            code="recommendation_not_open",
        )
        incident = incident_row(conn, int(recommendation["incident_id"]))
        if incident["status"] == "closed":
            raise StateError(
                f"incident {incident['reference']} is closed; corrective"
                " actions belong on an open incident",
                code="incident_closed",
            )
        cursor = conn.execute(
            "INSERT INTO corrective_actions (incident_id, description, owner,"
            " due_on, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                int(recommendation["incident_id"]),
                recommendation["description"],
                recommendation["owner"],
                recommendation["due_on"],
                actor,
                db.now_iso(),
            ),
        )
        action_id = int(cursor.lastrowid or 0)
        conn.execute(
            "UPDATE investigation_recommendations SET status = 'actioned',"
            " corrective_action_id = ?, actioned_by = ?, actioned_on = ?"
            " WHERE id = ?",
            (action_id, actor, actioned_on.isoformat(), recommendation_id),
        )
        db.audit(
            conn,
            actor,
            "investigation.recommendation_actioned",
            "incident_investigation",
            int(recommendation["investigation_id"]),
            {"recommendation_id": recommendation_id, "corrective_action_id": action_id},
        )
        return _recommendation_row(conn, recommendation_id)


def reject_recommendation(
    db: Database,
    *,
    actor: str,
    recommendation_id: int,
    reason: str,
    rejected_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reject reason")
    with db.transaction() as conn:
        recommendation = _recommendation_row(conn, recommendation_id)
        require_status(
            recommendation,
            ("open",),
            f"recommendation {recommendation_id} is"
            f" {recommendation['status']} and cannot be rejected",
            code="recommendation_not_open",
        )
        conn.execute(
            "UPDATE investigation_recommendations SET status = 'rejected',"
            " rejected_by = ?, rejected_on = ?, reject_reason = ? WHERE id = ?",
            (actor, rejected_on.isoformat(), clean_reason, recommendation_id),
        )
        db.audit(
            conn,
            actor,
            "investigation.recommendation_rejected",
            "incident_investigation",
            int(recommendation["investigation_id"]),
            {"recommendation_id": recommendation_id, "reason": clean_reason},
        )
        return _recommendation_row(conn, recommendation_id)


def list_recommendations(
    db: Database,
    *,
    status: str | None = None,
    owner: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clean_status = choice_or_none(status, RECOMMENDATION_STATUSES, field="recommendation status")
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT r.*, v.reference AS investigation_reference,"
            " i.reference AS incident_reference,"
            " a.status AS corrective_action_status"
            " FROM investigation_recommendations r"
            " JOIN incident_investigations v ON v.id = r.investigation_id"
            " JOIN incidents i ON i.id = v.incident_id"
            " LEFT JOIN corrective_actions a ON a.id = r.corrective_action_id"
            " WHERE (? IS NULL OR r.status = ?)"
            " AND (? IS NULL OR r.owner = ?)"
            " ORDER BY r.due_on, r.id",
            (clean_status, clean_status, owner, owner),
        )
    for row in rows:
        due = date.fromisoformat(str(row["due_on"]))
        row["overdue"] = row["status"] == "open" and due < when
        row["days_overdue"] = (when - due).days if row["overdue"] else 0
    return rows
