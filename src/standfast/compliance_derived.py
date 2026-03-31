"""Derived compliance obligations: sync from expiries that exist.

The calendar would be a second place to type dates the system
already knows -- policy end dates, card and licence expiries, maintenance due
dates, statutory inspection dues -- and second copies drift.
``sync_derived_obligations`` projects those expiries into
obligations keyed by ``source_key``: re-syncing updates a moved
due date in place, never duplicates, never resurrects a completed
or cancelled obligation, and retires (cancels, with the reason
stated) derived obligations whose source is no longer current --
a cancelled policy must not keep nagging. Owner edits survive
re-sync; only title and due date track the source.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.compliance import _insert_obligation
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_text

# (source name, obligation kind, query yielding entity_id, due_on, title)
_SOURCES: tuple[tuple[str, str, str], ...] = (
    (
        "insurance_policy",
        "insurance",
        "SELECT id AS entity_id, valid_to AS due_on,"
        " 'Renew ' || kind || ' policy ' || reference AS title"
        " FROM insurance_policies WHERE status = 'active'",
    ),
    (
        "crew_certification",
        "certification",
        "SELECT c.id AS entity_id, c.expires_on AS due_on,"
        " 'Renew ' || t.name || ' card for ' || m.name AS title"
        " FROM crew_certifications c"
        " JOIN crew_members m ON m.id = c.member_id"
        " JOIN certification_types t ON t.id = c.certification_type_id"
        " WHERE c.revoked_on IS NULL AND c.expires_on IS NOT NULL"
        " AND NOT EXISTS (SELECT 1 FROM crew_certifications newer"
        "                 WHERE newer.renewed_from_id = c.id)",
    ),
    (
        "maintenance_schedule",
        "maintenance",
        "SELECT id AS entity_id, next_due_on AS due_on,"
        " 'Maintenance due: ' || service_kind || ' (' ||"
        " COALESCE(equipment_name, asset_kind) || ')' AS title"
        " FROM maintenance_schedules"
        " WHERE status = 'active' AND next_due_on IS NOT NULL",
    ),
    (
        "driver_licence",
        "certification",
        "SELECT l.id AS entity_id, l.expires_on AS due_on,"
        " 'Renew category ' || l.category || ' licence for ' || m.name AS title"
        " FROM driver_licences l JOIN crew_members m ON m.id = l.member_id"
        " WHERE l.status = 'active'",
    ),
    (
        "competency_assessment",
        "certification",
        "SELECT a.id AS entity_id, a.expires_on AS due_on,"
        " 'Reassess ' || c.code || ' competency for ' || m.name AS title"
        " FROM competency_assessments a"
        " JOIN crew_members m ON m.id = a.member_id AND m.active = 1"
        " JOIN training_courses c ON c.id = a.course_id"
        " WHERE a.expires_on IS NOT NULL"
        " AND a.id = (SELECT latest.id FROM competency_assessments latest"
        "             WHERE latest.member_id = a.member_id"
        "             AND latest.course_id = a.course_id"
        "             ORDER BY latest.assessed_on DESC, latest.id DESC LIMIT 1)",
    ),
    (
        "yard_audit_action",
        "inspection",
        "SELECT i.id AS entity_id, i.action_due_on AS due_on,"
        " 'Yard audit action due: ' || i.area || ' (' || a.reference || ')' AS title"
        " FROM yard_audit_items i JOIN yard_audits a ON a.id = i.audit_id"
        " WHERE i.action_status = 'open'",
    ),
    (
        "portal_grant",
        "policy_review",
        "SELECT g.id AS entity_id, g.valid_to AS due_on,"
        " 'Portal grant ' || g.reference || ' expires for '"
        " || g.contact_name || ' (' || c.name || ')' AS title"
        " FROM portal_access_grants g"
        " JOIN customers c ON c.id = g.customer_id"
        " WHERE g.status = 'active'",
    ),
    (
        "inspection",
        "inspection",
        "SELECT i.id AS entity_id, i.next_due_date AS due_on,"
        " 'Statutory inspection due for hire ' || h.reference AS title"
        " FROM inspections i JOIN hires h ON h.id = i.hire_id"
        " WHERE h.status = 'on_hire'"
        " AND i.id = (SELECT MAX(latest.id) FROM inspections latest"
        "             WHERE latest.hire_id = i.hire_id)",
    ),
)


def _sync_source(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    owner: str,
    source: str,
    kind: str,
    query: str,
    counts: dict[str, int],
    seen_keys: set[str],
) -> None:
    for row in fetch_all(conn, query):
        source_key = f"{source}:{row['entity_id']}"
        seen_keys.add(source_key)
        existing = conn.execute(
            "SELECT id, title, due_on, status FROM compliance_obligations WHERE source_key = ?",
            (source_key,),
        ).fetchone()
        if existing is None:
            _insert_obligation(
                conn,
                db,
                actor=actor,
                kind=kind,
                title=str(row["title"]),
                owner=owner,
                due_on=date.fromisoformat(str(row["due_on"])),
                recurrence_months=None,
                warning_days=30,
                source_type="derived",
                source_key=source_key,
                entity_type=source,
                entity_id=int(row["entity_id"]),
                parent_obligation_id=None,
                notes=None,
            )
            counts["created"] += 1
        elif existing["status"] != "open":
            counts["skipped_closed"] += 1
        elif existing["title"] != row["title"] or existing["due_on"] != row["due_on"]:
            conn.execute(
                "UPDATE compliance_obligations SET title = ?, due_on = ? WHERE id = ?",
                (row["title"], row["due_on"], existing["id"]),
            )
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1


def sync_derived_obligations(db: Database, *, actor: str, owner: str = "ops") -> Row:
    """Project current expiries into obligations; retire stale ones."""
    actor = require_actor(actor)
    clean_owner = require_text(owner, field="obligation owner", max_length=120)
    counts = {"created": 0, "updated": 0, "unchanged": 0, "skipped_closed": 0, "retired": 0}
    seen_keys: set[str] = set()
    with db.transaction() as conn:
        for source, kind, query in _SOURCES:
            _sync_source(
                conn,
                db,
                actor=actor,
                owner=clean_owner,
                source=source,
                kind=kind,
                query=query,
                counts=counts,
                seen_keys=seen_keys,
            )
        stale = fetch_all(
            conn,
            "SELECT id, source_key FROM compliance_obligations"
            " WHERE source_type = 'derived' AND status = 'open'",
        )
        for row in stale:
            if row["source_key"] not in seen_keys:
                conn.execute(
                    "UPDATE compliance_obligations SET status = 'cancelled',"
                    " cancelled_by = ?, cancelled_at = ?,"
                    " cancel_reason = 'source no longer current' WHERE id = ?",
                    (actor, db.now_iso(), row["id"]),
                )
                counts["retired"] += 1
        db.audit(
            conn, actor, "compliance.sync_derived", "compliance_obligation", None, dict(counts)
        )
    return {"owner": clean_owner, **counts}
