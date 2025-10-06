"""Investigation recommendations and their conversion to actions.

A recommendation is the investigation's proposed change. It either
becomes a corrective action on the incident -- the existing tracked
mechanism, so overdue reporting and the incident-closure gate see
it -- or is rejected with a reason. There is no third state where
a recommendation quietly dies: sign-off is refused while any
recommendation is undecided (see :mod:`standfast.investigations`).
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import StateError
from standfast.incidents import incident_row
from standfast.investigations import LIVE_STATUSES, investigation_row
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import (
    choice_or_none,
    require_actor,
    require_choice,
    require_date_not_before,
    require_status,
    require_text,
)

RECOMMENDATION_PRIORITIES = ("low", "medium", "high", "critical")
RECOMMENDATION_STATUSES = ("open", "actioned", "rejected")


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
