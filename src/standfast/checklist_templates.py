"""Checklist templates: ordered prompts with severities.

A template with inspections in progress cannot change under the
inspector: adding items is refused while any checklist from it
is in progress, and retiring a template does not touch history.
The standard template is configured data installed idempotently,
the same pattern as certification requirements.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError
from standfast.inspections import DEFECT_SEVERITIES
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

TEMPLATE_STATUSES = ("active", "retired")


def _template_row(conn: sqlite3.Connection, template_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM checklist_templates WHERE id = ?",
        (template_id,),
        f"checklist template {template_id} does not exist",
        code="checklist_template_not_found",
    )


def create_template(
    db: Database, *, actor: str, code: str, name: str, notes: str | None = None
) -> Row:
    actor = require_actor(actor)
    clean_code = require_text(code, field="template code", max_length=32).upper()
    clean_name = require_text(name, field="template name")
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM checklist_templates WHERE code = ?", (clean_code,)):
            raise ConflictError(
                f"checklist template {clean_code} already exists",
                code="checklist_template_exists",
            )
        cursor = conn.execute(
            "INSERT INTO checklist_templates (code, name, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (clean_code, clean_name, optional_text(notes, field="notes"), actor, db.now_iso()),
        )
        template_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "checklist.template_create",
            "checklist_template",
            template_id,
            {"code": clean_code},
        )
        return _template_row(conn, template_id)


def list_templates(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, TEMPLATE_STATUSES, field="template status")
    return filtered_rows(
        db,
        "SELECT t.*, (SELECT COUNT(*) FROM checklist_items i"
        " WHERE i.template_id = t.id) AS item_count FROM checklist_templates t",
        filters={"t.status = ?": status},
        suffix=" ORDER BY t.code",
    )


def get_template(db: Database, template_id: int) -> Row:
    with db.read() as conn:
        template = _template_row(conn, template_id)
        template["items"] = fetch_all(
            conn,
            "SELECT * FROM checklist_items WHERE template_id = ? ORDER BY sequence",
            (template_id,),
        )
    return template


def add_item(
    db: Database,
    *,
    actor: str,
    template_id: int,
    prompt: str,
    severity: str = "major",
    guidance: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_prompt = require_text(prompt, field="checklist prompt", max_length=500)
    clean_severity = require_choice(severity, DEFECT_SEVERITIES, field="item severity")
    with db.transaction() as conn:
        template = _template_row(conn, template_id)
        require_status(
            template,
            ("active",),
            f"template {template['code']} is retired; items cannot change",
            code="checklist_template_retired",
        )
        in_progress = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM checklist_inspections"
            " WHERE template_id = ? AND status = 'in_progress'",
            (template_id,),
        )
        if in_progress is not None and int(in_progress["n"]) > 0:
            raise ConflictError(
                f"template {template['code']} has inspections in progress;"
                " finish or abandon them before changing items",
                code="checklist_template_in_use",
            )
        row = fetch_one(
            conn,
            "SELECT COALESCE(MAX(sequence), 0) AS top FROM checklist_items WHERE template_id = ?",
            (template_id,),
        )
        sequence = int(row["top"]) + 1 if row is not None else 1
        cursor = conn.execute(
            "INSERT INTO checklist_items (template_id, sequence, prompt, severity,"
            " guidance, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                template_id,
                sequence,
                clean_prompt,
                clean_severity,
                optional_text(guidance, field="guidance"),
                db.now_iso(),
            ),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "checklist.item_add",
            "checklist_template",
            template_id,
            {"item_id": item_id, "sequence": sequence},
        )
        return require_row(
            conn,
            "SELECT * FROM checklist_items WHERE id = ?",
            (item_id,),
            "checklist item vanished",
            code="checklist_item_not_found",
        )


def retire_template(db: Database, *, actor: str, template_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        template = _template_row(conn, template_id)
        require_status(
            template,
            ("active",),
            f"template {template['code']} is already retired",
            code="checklist_template_retired",
        )
        conn.execute(
            "UPDATE checklist_templates SET status = 'retired', retired_by = ?,"
            " retired_at = ? WHERE id = ?",
            (actor, db.now_iso(), template_id),
        )
        db.audit(conn, actor, "checklist.template_retire", "checklist_template", template_id)
        return _template_row(conn, template_id)


def install_standard_template(db: Database, *, actor: str) -> Row:
    """Idempotently install the standard scaffold checklist."""
    actor = require_actor(actor)
    items = (
        ("Base plates and sole boards bearing evenly", "major"),
        ("Standards plumb and braced in both directions", "critical"),
        ("Ledgers and transoms complete and couplers tight", "critical"),
        ("Ties to the structure at the designed pattern", "critical"),
        ("Boards complete, no splits or excessive deflection", "major"),
        ("Guardrails and toe boards on every working lift", "critical"),
        ("Ladder access secured and trap doors closing", "major"),
        ("Loading bay gates closing and signage displayed", "minor"),
        ("No unauthorised alterations since last inspection", "major"),
        ("Scaffold tag present and legible", "minor"),
    )
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM checklist_templates WHERE code = 'STANDARD'")
        if existing is not None:
            return get_template(db, int(existing["id"]))
    template = create_template(
        db, actor=actor, code="STANDARD", name="Standard scaffold inspection"
    )
    for prompt, severity in items:
        add_item(db, actor=actor, template_id=int(template["id"]), prompt=prompt, severity=severity)
    return get_template(db, int(template["id"]))
