"""Certification types and the requirements that make them matter.

A type is a kind of card -- scaffolder, working at height, driving
licence -- with a validity in whole months (``None`` means the card
does not expire). Migration 8 seeds the standard types; a yard adds
its own for client- or jurisdiction-specific cards.

A requirement says members in a role need a type for a job kind.
Either side may be ``None`` meaning "any": a requirement with only a
role applies on every job kind, one with only a job kind applies to
every role on that job. Requirements are configured data, not code,
because jurisdictions and clients differ -- and because a yard that
has not configured them yet must not find its diary suddenly
refusing every job. Eligibility enforcement (see
:mod:`standfast.eligibility`) starts when requirements exist;
:func:`install_standard_requirements` installs the usual matrix in
one audited step.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)

CERTIFICATION_TYPE_STATUSES = ("active", "inactive")


def certification_type_row(conn: sqlite3.Connection, type_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM certification_types WHERE id = ?", (type_id,))
    if row is None:
        raise NotFoundError(
            f"certification type {type_id} does not exist",
            code="certification_type_not_found",
        )
    return row


def certification_type_by_code(conn: sqlite3.Connection, code: str) -> Row:
    clean = require_sku(code)
    row = fetch_one(conn, "SELECT * FROM certification_types WHERE code = ?", (clean,))
    if row is None:
        raise NotFoundError(
            f"certification type {clean} does not exist",
            code="certification_type_not_found",
        )
    return row


def create_certification_type(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    validity_months: int | None = None,
    category: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_sku(code)
    clean_name = require_text(name, field="certification type name")
    if validity_months is not None:
        require_positive_int(validity_months, field="validity months")
    with db.transaction() as conn:
        if (
            fetch_one(conn, "SELECT id FROM certification_types WHERE code = ?", (clean_code,))
            is not None
        ):
            raise ConflictError(
                f"certification type {clean_code} already exists",
                code="certification_type_exists",
            )
        cursor = conn.execute(
            "INSERT INTO certification_types (code, name, validity_months, category,"
            " notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                validity_months,
                optional_text(category, field="category", max_length=50),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        type_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="certification_type.create",
            entity_type="certification_type",
            entity_id=type_id,
            detail={"code": clean_code, "validity_months": validity_months},
        )
        return certification_type_row(conn, type_id)


def set_certification_type_status(db: Database, *, actor: str, code: str, status: str) -> Row:
    """Deactivate a type: existing cards stay readable, new grants refuse."""
    actor = require_actor(actor)
    clean_status = require_choice(status, CERTIFICATION_TYPE_STATUSES, field="type status")
    with db.transaction() as conn:
        row = certification_type_by_code(conn, code)
        conn.execute(
            "UPDATE certification_types SET status = ? WHERE id = ?",
            (clean_status, row["id"]),
        )
        db.audit(
            conn,
            actor=actor,
            action="certification_type.status",
            entity_type="certification_type",
            entity_id=int(row["id"]),
            detail={"code": row["code"], "from": row["status"], "to": clean_status},
        )
        return certification_type_row(conn, int(row["id"]))


def list_certification_types(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, CERTIFICATION_TYPE_STATUSES, field="type status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT t.*, COUNT(c.id) AS cards_held FROM certification_types t"
            " LEFT JOIN crew_certifications c ON c.certification_type_id = t.id"
            " AND c.revoked_on IS NULL"
            " WHERE (? IS NULL OR t.status = ?) GROUP BY t.id ORDER BY t.code",
            (status, status),
        )
