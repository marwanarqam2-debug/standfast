"""Training records: courses attended, passed or failed.

Training is evidence, not a card: completing a course never grants a
certification by itself. A record may name the certification type it
supports (a refresher for working at height, say), but the card is
granted separately in :mod:`standfast.certifications` when the issuer
issues it. That separation keeps eligibility honest -- attendance
alone does not put anyone on a scaffold.

A record may carry its own expiry (the provider's refresher cycle);
the expiring report surfaces records running out so refreshers can be
booked before the card they support lapses.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.certification_types import certification_type_by_code
from standfast.certifications import member_row
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text

TRAINING_RESULTS = ("pass", "fail", "attended")

TRAINING_SELECT = (
    "SELECT tr.*, m.name AS member_name, m.role AS member_role,"
    " m.crew_id AS crew_id, cr.name AS crew_name, t.code AS type_code"
    " FROM training_records tr"
    " JOIN crew_members m ON m.id = tr.member_id"
    " JOIN crews cr ON cr.id = m.crew_id"
    " LEFT JOIN certification_types t ON t.id = tr.certification_type_id"
)


def _training_row(conn: sqlite3.Connection, record_id: int) -> Row:
    row = fetch_one(conn, TRAINING_SELECT + " WHERE tr.id = ?", (record_id,))
    if row is None:
        raise NotFoundError(
            f"training record {record_id} does not exist", code="training_not_found"
        )
    return row


def record_training(
    db: Database,
    *,
    actor: str,
    member_id: int,
    title: str,
    completed_on: date,
    provider: str | None = None,
    expires_on: date | None = None,
    result: str = "attended",
    code: str | None = None,
    reference: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="training title")
    clean_result = require_choice(result, TRAINING_RESULTS, field="training result")
    if expires_on is not None and expires_on < completed_on:
        raise ValidationError(
            f"training expiry {expires_on.isoformat()} is before completion "
            f"{completed_on.isoformat()}",
            code="training_expiry_before_completion",
        )
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        type_id = None
        if code is not None:
            type_id = int(certification_type_by_code(conn, code)["id"])
        cursor = conn.execute(
            "INSERT INTO training_records (member_id, certification_type_id, title,"
            " provider, completed_on, expires_on, result, reference, notes,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                type_id,
                clean_title,
                optional_text(provider, field="provider", max_length=100),
                completed_on.isoformat(),
                expires_on.isoformat() if expires_on else None,
                clean_result,
                optional_text(reference, field="reference", max_length=100),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        record_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="training.record",
            entity_type="training_record",
            entity_id=record_id,
            detail={
                "member": member["name"],
                "title": clean_title,
                "completed_on": completed_on.isoformat(),
                "result": clean_result,
                "code": code.upper() if code else None,
            },
        )
        return _training_row(conn, record_id)


def list_training(
    db: Database,
    *,
    member_id: int | None = None,
    crew_id: int | None = None,
    result: str | None = None,
) -> list[Row]:
    if result is not None:
        result = require_choice(result, TRAINING_RESULTS, field="training result")
    with db.read() as conn:
        if member_id is not None:
            member_row(conn, member_id)
        return fetch_all(
            conn,
            TRAINING_SELECT + " WHERE (? IS NULL OR tr.member_id = ?)"
            " AND (? IS NULL OR m.crew_id = ?)"
            " AND (? IS NULL OR tr.result = ?)"
            " ORDER BY tr.completed_on DESC, m.name, tr.id",
            (member_id, member_id, crew_id, crew_id, result, result),
        )


def expiring_training(
    db: Database, *, as_of: date | None = None, within_days: int = 90
) -> list[Row]:
    """Records expired or expiring within the window, soonest first."""
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="int_negative")
    when = as_of or date.today()
    horizon = when + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            TRAINING_SELECT + " WHERE tr.expires_on IS NOT NULL AND tr.expires_on <= ?"
            " ORDER BY tr.expires_on, m.name",
            (horizon.isoformat(),),
        )
    for row in rows:
        expires = date.fromisoformat(str(row["expires_on"]))
        row["days_remaining"] = (expires - when).days
        row["status"] = "expired" if expires < when else "expiring"
    return rows
