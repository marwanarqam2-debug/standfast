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

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.jobs import JOB_KINDS
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)
from standfast.workforce import CREW_ROLES

CERTIFICATION_TYPE_STATUSES = ("active", "inactive")

# The usual matrix: (type code, job kinds, roles). Erecting,
# dismantling and repair put scaffolders at height; inspecting needs
# an inspector; driving needs a licence. Labourers are supervised
# rather than carded, so no standard requirement names them -- a yard
# that cards everyone adds its own.
STANDARD_REQUIREMENTS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "SCAFFOLDER",
        ("erect", "dismantle", "repair"),
        ("supervisor", "advanced", "scaffolder"),
    ),
    (
        "WORKING_AT_HEIGHT",
        ("erect", "dismantle", "repair"),
        ("supervisor", "advanced", "scaffolder"),
    ),
    ("SCAFFOLD_INSPECTOR", ("inspect",), ("supervisor", "advanced")),
    ("DRIVING_LICENCE", ("deliver", "collect"), ("driver",)),
)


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


def _requirement_row(conn: sqlite3.Connection, requirement_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT r.*, t.code AS type_code, t.name AS type_name"
        " FROM certification_requirements r"
        " JOIN certification_types t ON t.id = r.certification_type_id"
        " WHERE r.id = ?",
        (requirement_id,),
    )
    if row is None:
        raise NotFoundError(
            f"certification requirement {requirement_id} does not exist",
            code="certification_requirement_not_found",
        )
    return row


def add_certification_requirement(
    db: Database,
    *,
    actor: str,
    code: str,
    job_kind: str | None = None,
    role: str | None = None,
) -> Row:
    """Require ``code`` for a job kind and/or role (``None`` means any)."""
    actor = require_actor(actor)
    if job_kind is None and role is None:
        raise ValidationError(
            "a requirement needs a job kind, a role, or both",
            code="certification_requirement_scope_missing",
        )
    clean_kind = (
        require_choice(job_kind, JOB_KINDS, field="job kind") if job_kind is not None else None
    )
    clean_role = require_choice(role, CREW_ROLES, field="role") if role is not None else None
    with db.transaction() as conn:
        type_row = certification_type_by_code(conn, code)
        duplicate = fetch_one(
            conn,
            "SELECT id FROM certification_requirements"
            " WHERE certification_type_id = ?"
            " AND COALESCE(job_kind, '') = COALESCE(?, '')"
            " AND COALESCE(role, '') = COALESCE(?, '')",
            (type_row["id"], clean_kind, clean_role),
        )
        if duplicate is not None:
            raise ConflictError(
                f"{type_row['code']} is already required for "
                f"{clean_kind or 'any job'} / {clean_role or 'any role'}",
                code="certification_requirement_exists",
            )
        cursor = conn.execute(
            "INSERT INTO certification_requirements (certification_type_id, job_kind,"
            " role, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (type_row["id"], clean_kind, clean_role, actor, db.now_iso()),
        )
        requirement_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="certification_requirement.add",
            entity_type="certification_requirement",
            entity_id=requirement_id,
            detail={"code": type_row["code"], "job_kind": clean_kind, "role": clean_role},
        )
        return _requirement_row(conn, requirement_id)


def remove_certification_requirement(db: Database, *, actor: str, requirement_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _requirement_row(conn, requirement_id)
        conn.execute("DELETE FROM certification_requirements WHERE id = ?", (requirement_id,))
        db.audit(
            conn,
            actor=actor,
            action="certification_requirement.remove",
            entity_type="certification_requirement",
            entity_id=requirement_id,
            detail={
                "code": row["type_code"],
                "job_kind": row["job_kind"],
                "role": row["role"],
            },
        )
        return row


def list_certification_requirements(
    db: Database, *, job_kind: str | None = None, role: str | None = None
) -> list[Row]:
    if job_kind is not None:
        job_kind = require_choice(job_kind, JOB_KINDS, field="job kind")
    if role is not None:
        role = require_choice(role, CREW_ROLES, field="role")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT r.*, t.code AS type_code, t.name AS type_name"
            " FROM certification_requirements r"
            " JOIN certification_types t ON t.id = r.certification_type_id"
            " WHERE (? IS NULL OR r.job_kind = ? OR r.job_kind IS NULL)"
            " AND (? IS NULL OR r.role = ? OR r.role IS NULL)"
            " ORDER BY t.code, r.job_kind, r.role",
            (job_kind, job_kind, role, role),
        )


def install_standard_requirements(db: Database, *, actor: str) -> Row:
    """Install the standard matrix, skipping rows already present.

    Idempotent and additive: a yard's own extra requirements are left
    alone, and re-running after a partial manual setup completes the
    matrix rather than failing on the first duplicate.
    """
    actor = require_actor(actor)
    installed = 0
    skipped = 0
    with db.transaction() as conn:
        for code, kinds, roles in STANDARD_REQUIREMENTS:
            type_row = certification_type_by_code(conn, code)
            for kind in kinds:
                for role in roles:
                    existing = fetch_one(
                        conn,
                        "SELECT id FROM certification_requirements"
                        " WHERE certification_type_id = ? AND job_kind = ? AND role = ?",
                        (type_row["id"], kind, role),
                    )
                    if existing is not None:
                        skipped += 1
                        continue
                    conn.execute(
                        "INSERT INTO certification_requirements"
                        " (certification_type_id, job_kind, role, created_by, created_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (type_row["id"], kind, role, actor, db.now_iso()),
                    )
                    installed += 1
        db.audit(
            conn,
            actor=actor,
            action="certification_requirement.install_standard",
            entity_type="certification_requirement",
            entity_id=None,
            detail={"installed": installed, "skipped": skipped},
        )
    return {"installed": installed, "skipped": skipped, "total": installed + skipped}
