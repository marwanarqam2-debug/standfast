"""Near-miss log: reported by one person, reviewed by another."""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, filtered_rows, require_row, transition_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_text,
)
from standfast.welfare import (
    NEAR_MISS_CATEGORIES,
    NEAR_MISS_SEVERITIES,
    NEAR_MISS_STATUSES,
    welfare_row,
)
from standfast.workforce import member_row


def log_near_miss(
    db: Database,
    *,
    actor: str,
    occurred_on: date,
    category: str,
    severity: str,
    description: str,
    site_id: int | None = None,
    member_id: int | None = None,
    welfare_check_id: int | None = None,
    immediate_action: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_category = require_choice(category, NEAR_MISS_CATEGORIES, field="near-miss category")
    clean_severity = require_choice(severity, NEAR_MISS_SEVERITIES, field="near-miss severity")
    with db.transaction() as conn:
        if member_id is not None:
            member_row(conn, member_id)
        if site_id is not None:
            require_row(
                conn,
                "SELECT id FROM sites WHERE id = ?",
                (site_id,),
                f"site {site_id} does not exist",
                code="site_not_found",
            )
        if welfare_check_id is not None:
            welfare_row(conn, welfare_check_id)
        cursor = conn.execute(
            "INSERT INTO near_miss_log (reference, occurred_on, site_id, member_id,"
            " welfare_check_id, category, severity, description, immediate_action,"
            " reported_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                occurred_on.isoformat(),
                site_id,
                member_id,
                welfare_check_id,
                clean_category,
                clean_severity,
                require_text(description, field="description", max_length=2000),
                optional_text(immediate_action, field="immediate action", max_length=1000),
                actor,
                db.now_iso(),
            ),
        )
        near_miss_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "near_miss_log", near_miss_id, "NM")
        db.audit(
            conn,
            actor,
            "near_miss.log",
            "near_miss",
            near_miss_id,
            {"reference": reference, "category": clean_category, "severity": clean_severity},
        )
        return near_miss_row(conn, near_miss_id)


_NEAR_MISS_SELECT = (
    "SELECT n.*, s.name AS site_name, m.name AS member_name"
    " FROM near_miss_log n LEFT JOIN sites s ON s.id = n.site_id"
    " LEFT JOIN crew_members m ON m.id = n.member_id"
)


def near_miss_row(conn: sqlite3.Connection, near_miss_id: int) -> Row:
    return require_row(
        conn,
        _NEAR_MISS_SELECT + " WHERE n.id = ?",
        (near_miss_id,),
        f"near miss {near_miss_id} does not exist",
        code="near_miss_not_found",
    )


def get_near_miss(db: Database, near_miss_id: int) -> Row:
    with db.read() as conn:
        return near_miss_row(conn, near_miss_id)


def list_near_misses(
    db: Database,
    *,
    status: str | None = None,
    severity: str | None = None,
    category: str | None = None,
) -> list[Row]:
    return filtered_rows(
        db,
        _NEAR_MISS_SELECT,
        filters={
            "n.status = ?": choice_or_none(status, NEAR_MISS_STATUSES, field="near-miss status"),
            "n.severity = ?": choice_or_none(
                severity, NEAR_MISS_SEVERITIES, field="near-miss severity"
            ),
            "n.category = ?": choice_or_none(
                category, NEAR_MISS_CATEGORIES, field="near-miss category"
            ),
        },
        suffix=" ORDER BY n.occurred_on DESC, n.id DESC",
    )


def review_near_miss(
    db: Database,
    *,
    actor: str,
    near_miss_id: int,
    review_notes: str,
    reviewed_on: date | None = None,
    close: bool = False,
) -> Row:
    """Segregated review; closing needs the notes to say what changed."""
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        if actor == row["reported_by"]:
            raise ValidationError(
                "the reporter cannot review their own near miss",
                code="near_miss_review_segregated",
            )

    return transition_row(
        db,
        actor,
        "near_miss_log",
        near_miss_id,
        near_miss_row,
        ("open", "reviewed") if close else ("open",),
        {
            "status": "closed" if close else "reviewed",
            "reviewed_by": actor,
            "reviewed_on": (reviewed_on or date.today()).isoformat(),
            "review_notes": require_text(review_notes, field="review notes", max_length=2000),
        },
        action="near_miss.close" if close else "near_miss.review",
        entity_type="near_miss",
        code="near_miss_transition_invalid",
        label="near miss",
        tail=" and cannot be reviewed",
        guard=guard,
    )
