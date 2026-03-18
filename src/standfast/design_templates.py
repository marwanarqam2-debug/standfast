"""Design library: templates from finalised designs, traced uses.

Only a finalised design can become a template -- a draft is still
moving, and a library entry that changes under its users is worse
than none. Instantiating merges stated overrides into the frozen
spec (unknown fields refuse, a null override removes an optional
field, required fields cannot be removed) and saves a new draft
design through the same insert path as any saved design, so the
result is recomputed, never copied. Every use records the exact
overrides, and usage statistics name the templates nobody uses.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from standfast.design_kinds import DESIGN_KINDS
from standfast.designs import check_design_links, design_row, insert_design
from standfast.errors import ConflictError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

TEMPLATE_STATUSES = ("active", "archived")


def _present(row: Row) -> Row:
    row["spec"] = json.loads(str(row["spec_json"]))
    del row["spec_json"]
    return row


def _template_row(conn: sqlite3.Connection, template_id: int) -> Row:
    return require_row(
        conn,
        "SELECT t.*, d.reference AS source_reference, d.name AS source_name"
        " FROM design_templates t JOIN designs d ON d.id = t.source_design_id"
        " WHERE t.id = ?",
        (template_id,),
        f"design template {template_id} does not exist",
        code="design_template_not_found",
    )


def create_template(
    db: Database,
    *,
    actor: str,
    design_id: int,
    name: str,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="template name")
    with db.transaction() as conn:
        design = design_row(conn, design_id)
        if design["status"] != "final":
            raise ValidationError(
                f"design {design['reference']} is {design['status']};"
                " only a finalised design becomes a library template",
                code="design_template_source_not_final",
            )
        duplicate = fetch_all(conn, "SELECT id FROM design_templates WHERE name = ?", (clean_name,))
        if duplicate:
            raise ConflictError(
                f"a design template named {clean_name!r} already exists",
                code="design_template_exists",
            )
        cursor = conn.execute(
            "INSERT INTO design_templates (reference, name, source_design_id, kind,"
            " spec_json, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                design_id,
                design["kind"],
                design["spec_json"],
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        template_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "design_templates", template_id, "DTPL")
        db.audit(
            conn,
            actor,
            "design.template_create",
            "design_template",
            template_id,
            {"source_design_id": design_id, "kind": design["kind"]},
        )
        return _present(_template_row(conn, template_id))


def list_templates(
    db: Database, *, status: str | None = None, kind: str | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, TEMPLATE_STATUSES, field="template status")
    if kind is not None and kind not in DESIGN_KINDS:
        raise ValidationError(f"unknown design kind: {kind!r}", code="design_kind_invalid")
    rows = filtered_rows(
        db,
        "SELECT t.*, d.reference AS source_reference, d.name AS source_name,"
        " COUNT(u.id) AS uses FROM design_templates t"
        " JOIN designs d ON d.id = t.source_design_id"
        " LEFT JOIN design_template_uses u ON u.template_id = t.id",
        filters={"t.status = ?": status, "t.kind = ?": kind},
        suffix=" GROUP BY t.id ORDER BY t.name, t.id",
    )
    return [_present(row) for row in rows]


def get_template(db: Database, template_id: int) -> Row:
    with db.read() as conn:
        template = _present(_template_row(conn, template_id))
        template["uses"] = fetch_all(
            conn,
            "SELECT u.*, d.reference AS design_reference, d.name AS design_name,"
            " d.status AS design_status FROM design_template_uses u"
            " JOIN designs d ON d.id = u.design_id WHERE u.template_id = ?"
            " ORDER BY u.id",
            (template_id,),
        )
    for use in template["uses"]:
        use["overrides"] = json.loads(str(use["overrides_json"]))
        del use["overrides_json"]
    template["use_count"] = len(template["uses"])
    return template


def archive_template(db: Database, *, actor: str, template_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        template = _template_row(conn, template_id)
        require_status(
            template,
            ("active",),
            f"template {template['reference']} is already archived",
            code="design_template_transition_invalid",
        )
        conn.execute(
            "UPDATE design_templates SET status = 'archived', archived_by = ?,"
            " archived_at = ? WHERE id = ?",
            (actor, db.now_iso(), template_id),
        )
        db.audit(conn, actor, "design.template_archive", "design_template", template_id)
        return _present(_template_row(conn, template_id))


def merge_overrides(kind: str, spec: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Template spec plus overrides; unknown/removing-required refuse."""
    _, required, optional, _ = DESIGN_KINDS[kind]
    unknown = sorted(set(overrides) - set(required) - set(optional))
    if unknown:
        raise ValidationError(
            f"unknown {kind} design field(s): {', '.join(unknown)}",
            code="design_field_unknown",
        )
    merged = dict(spec)
    for field, value in overrides.items():
        if value is None:
            if field in required:
                raise ValidationError(
                    f"{kind} design needs {field}; it cannot be removed by an override",
                    code="design_field_missing",
                )
            merged.pop(field, None)
        else:
            merged[field] = value
    return merged


def instantiate_template(
    db: Database,
    *,
    actor: str,
    template_id: int,
    name: str,
    overrides: dict[str, Any] | None = None,
    customer_id: int | None = None,
    site_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Save a new draft design from a template plus overrides."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="design name")
    clean_overrides = dict(overrides or {})
    with db.transaction() as conn:
        template = _template_row(conn, template_id)
        require_status(
            template,
            ("active",),
            f"template {template['reference']} is archived; it cannot be instantiated",
            code="design_template_archived",
        )
        spec = merge_overrides(
            str(template["kind"]),
            json.loads(str(template["spec_json"])),
            clean_overrides,
        )
        check_design_links(conn, customer_id=customer_id, site_id=site_id)
        design = insert_design(
            db,
            conn,
            actor=actor,
            name=clean_name,
            kind=str(template["kind"]),
            spec=spec,
            revision=1,
            parent_design_id=None,
            customer_id=customer_id,
            site_id=site_id,
            notes=notes,
        )
        cursor = conn.execute(
            "INSERT INTO design_template_uses (template_id, design_id, overrides_json,"
            " used_by, used_at) VALUES (?, ?, ?, ?, ?)",
            (
                template_id,
                design["id"],
                json.dumps(clean_overrides, sort_keys=True),
                actor,
                db.now_iso(),
            ),
        )
        use_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "design.template_instantiate",
            "design_template",
            template_id,
            {"design_id": design["id"], "overrides": clean_overrides},
        )
    return {
        "template_id": template_id,
        "template_reference": template["reference"],
        "use_id": use_id,
        "overrides": clean_overrides,
        "design": design,
    }


def template_usage(db: Database) -> Row:
    """Uses per template and kind, never-used templates named."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.id, t.reference, t.name, t.kind, t.status,"
            " COUNT(u.id) AS uses, MAX(u.used_at) AS last_used_at"
            " FROM design_templates t"
            " LEFT JOIN design_template_uses u ON u.template_id = t.id"
            " GROUP BY t.id ORDER BY uses DESC, t.name, t.id",
        )
        by_kind = fetch_all(
            conn,
            "SELECT t.kind, COUNT(DISTINCT t.id) AS templates, COUNT(u.id) AS uses"
            " FROM design_templates t"
            " LEFT JOIN design_template_uses u ON u.template_id = t.id"
            " GROUP BY t.kind ORDER BY t.kind",
        )
    return {
        "templates": rows,
        "by_kind": by_kind,
        "template_count": len(rows),
        "active_templates": sum(1 for row in rows if row["status"] == "active"),
        "total_uses": sum(int(row["uses"]) for row in rows),
        "never_used": [row["reference"] for row in rows if int(row["uses"]) == 0],
    }
