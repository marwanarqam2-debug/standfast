"""Inspection checklists: repeatable statutory inspections.

A template is an ordered list of prompts with severities. Starting
a checklist against an on-hire hire snapshots nothing -- items are
read from the template, so a template with inspections in progress
cannot change under the inspector: adding items is refused while
any checklist from it is in progress, and retiring a template does
not touch history.

Each item gets one recorded outcome (pass / fail / na) with an
optional photo path -- a path only, the evidence file itself is
never copied into the database. Completing requires every item
answered, derives the result (any major or critical failure is a
fail; minor failures only are advisory; otherwise pass), and
records the ordinary statutory inspection with one defect per
failed item, so open-critical guards keep working unchanged.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.inspections import DEFECT_SEVERITIES, record_inspection
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_status,
    require_text,
)

TEMPLATE_STATUSES = ("active", "retired")
CHECKLIST_STATUSES = ("in_progress", "completed", "abandoned")
OUTCOMES = ("pass", "fail", "na")


def _template_row(conn: sqlite3.Connection, template_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM checklist_templates WHERE id = ?",
        (template_id,),
        f"checklist template {template_id} does not exist",
        code="checklist_template_not_found",
    )


def _checklist_row(conn: sqlite3.Connection, checklist_id: int) -> Row:
    return require_row(
        conn,
        "SELECT ci.*, h.reference AS hire_reference, t.code AS template_code,"
        " t.name AS template_name FROM checklist_inspections ci"
        " JOIN hires h ON h.id = ci.hire_id"
        " JOIN checklist_templates t ON t.id = ci.template_id WHERE ci.id = ?",
        (checklist_id,),
        f"checklist inspection {checklist_id} does not exist",
        code="checklist_not_found",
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


def start_checklist(
    db: Database, *, actor: str, template_id: int, hire_id: int, started_on: date
) -> Row:
    actor = require_actor(actor)
    if started_on > date.today():
        raise ValidationError(
            f"start date {started_on.isoformat()} is in the future",
            code="checklist_start_future",
        )
    with db.transaction() as conn:
        template = _template_row(conn, template_id)
        require_status(
            template,
            ("active",),
            f"template {template['code']} is retired and cannot start inspections",
            code="checklist_template_retired",
        )
        hire = require_row(
            conn,
            "SELECT * FROM hires WHERE id = ?",
            (hire_id,),
            f"hire {hire_id} does not exist",
            code="hire_not_found",
        )
        if hire["status"] != "on_hire":
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; checklists need an on-hire hire",
                code="checklist_hire_not_on_hire",
            )
        count = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM checklist_items WHERE template_id = ?",
            (template_id,),
        )
        if count is None or int(count["n"]) == 0:
            raise ValidationError(
                f"template {template['code']} has no items to inspect against",
                code="checklist_template_empty",
            )
        cursor = conn.execute(
            "INSERT INTO checklist_inspections (reference, template_id, hire_id,"
            " inspector, started_on, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (template_id, hire_id, actor, started_on.isoformat(), actor, db.now_iso()),
        )
        checklist_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "checklist_inspections", checklist_id, "CHK")
        db.audit(
            conn,
            actor,
            "checklist.start",
            "checklist_inspection",
            checklist_id,
            {"hire_id": hire_id, "template_id": template_id},
        )
        return _checklist_row(conn, checklist_id)


def get_checklist(db: Database, checklist_id: int) -> Row:
    with db.read() as conn:
        checklist = _checklist_row(conn, checklist_id)
        checklist["results"] = fetch_all(
            conn,
            "SELECT i.sequence, i.prompt, i.severity, i.guidance, r.id AS result_id,"
            " r.outcome, r.photo_path, r.notes, r.defect_id, r.recorded_by"
            " FROM checklist_items i"
            " LEFT JOIN checklist_results r ON r.item_id = i.id"
            "  AND r.checklist_inspection_id = ?"
            " WHERE i.template_id = ? ORDER BY i.sequence",
            (checklist_id, checklist["template_id"]),
        )
    answered = sum(1 for row in checklist["results"] if row["outcome"] is not None)
    checklist["answered"] = answered
    checklist["item_count"] = len(checklist["results"])
    return checklist


def list_checklists(
    db: Database, *, status: str | None = None, hire_id: int | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, CHECKLIST_STATUSES, field="checklist status")
    return filtered_rows(
        db,
        "SELECT ci.*, h.reference AS hire_reference, t.code AS template_code"
        " FROM checklist_inspections ci JOIN hires h ON h.id = ci.hire_id"
        " JOIN checklist_templates t ON t.id = ci.template_id",
        filters={"ci.status = ?": status, "ci.hire_id = ?": hire_id},
        suffix=" ORDER BY ci.id DESC",
    )


def record_result(
    db: Database,
    *,
    actor: str,
    checklist_id: int,
    sequence: int,
    outcome: str,
    photo_path: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_positive_int(sequence, field="item sequence")
    clean_outcome = require_choice(outcome, OUTCOMES, field="item outcome")
    clean_photo = optional_text(photo_path, field="photo path", max_length=500)
    with db.transaction() as conn:
        checklist = _checklist_row(conn, checklist_id)
        require_status(
            checklist,
            ("in_progress",),
            f"checklist {checklist['reference']} is {checklist['status']}; results cannot change",
            code="checklist_not_in_progress",
        )
        item = fetch_one(
            conn,
            "SELECT * FROM checklist_items WHERE template_id = ? AND sequence = ?",
            (checklist["template_id"], sequence),
        )
        if item is None:
            raise ValidationError(
                f"template {checklist['template_code']} has no item {sequence}",
                code="checklist_item_unknown",
            )
        conn.execute(
            "INSERT INTO checklist_results (checklist_inspection_id, item_id, outcome,"
            " photo_path, notes, recorded_by, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (checklist_inspection_id, item_id) DO UPDATE SET"
            " outcome = excluded.outcome, photo_path = excluded.photo_path,"
            " notes = excluded.notes, recorded_by = excluded.recorded_by,"
            " recorded_at = excluded.recorded_at",
            (
                checklist_id,
                item["id"],
                clean_outcome,
                clean_photo,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        db.audit(
            conn,
            actor,
            "checklist.result",
            "checklist_inspection",
            checklist_id,
            {"sequence": sequence, "outcome": clean_outcome},
        )
    return get_checklist(db, checklist_id)


def derive_result(outcomes: list[tuple[str, str]]) -> str:
    """(outcome, severity) pairs -> pass / advisory / fail."""
    failures = [severity for outcome, severity in outcomes if outcome == "fail"]
    if any(severity in ("major", "critical") for severity in failures):
        return "fail"
    if failures:
        return "advisory"
    return "pass"


def complete_checklist(
    db: Database,
    *,
    actor: str,
    checklist_id: int,
    completed_on: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        checklist = _checklist_row(conn, checklist_id)
        require_status(
            checklist,
            ("in_progress",),
            f"checklist {checklist['reference']} is {checklist['status']};"
            " only an in-progress checklist can complete",
            code="checklist_not_in_progress",
        )
        rows = fetch_all(
            conn,
            "SELECT i.sequence, i.prompt, i.severity, r.id AS result_id, r.outcome,"
            " r.notes AS result_notes FROM checklist_items i"
            " LEFT JOIN checklist_results r ON r.item_id = i.id"
            "  AND r.checklist_inspection_id = ?"
            " WHERE i.template_id = ? ORDER BY i.sequence",
            (checklist_id, checklist["template_id"]),
        )
        missing = [int(row["sequence"]) for row in rows if row["outcome"] is None]
        if missing:
            raise ValidationError(
                "every item must be answered before completing; missing item(s) "
                + ", ".join(str(sequence) for sequence in missing),
                code="checklist_incomplete",
            )
        result = derive_result([(str(row["outcome"]), str(row["severity"])) for row in rows])
        defects = [
            (
                f"Checklist item {row['sequence']}: {row['prompt']}"
                + (f" -- {row['result_notes']}" if row["result_notes"] else ""),
                str(row["severity"]),
            )
            for row in rows
            if row["outcome"] == "fail"
        ]
        inspection = record_inspection(
            db,
            actor=actor,
            hire_id=int(checklist["hire_id"]),
            inspected_on=completed_on,
            result=result,
            defects=defects,
            notes=optional_text(notes, field="notes")
            or f"Checklist {checklist['reference']} ({checklist['template_code']})",
        )
        defect_ids = [int(defect["id"]) for defect in inspection["defects"]]
        # Defects come back severity-ordered; link by description match
        # instead of assuming insertion order survives the sort.
        by_description = {
            str(defect["description"]): int(defect["id"]) for defect in inspection["defects"]
        }
        for row, (description, _severity) in zip(
            [row for row in rows if row["outcome"] == "fail"], defects, strict=True
        ):
            conn.execute(
                "UPDATE checklist_results SET defect_id = ? WHERE id = ?",
                (by_description[description], row["result_id"]),
            )
        conn.execute(
            "UPDATE checklist_inspections SET status = 'completed', completed_on = ?,"
            " inspection_id = ?, result = ?, notes = ? WHERE id = ?",
            (
                completed_on.isoformat(),
                inspection["id"],
                result,
                optional_text(notes, field="notes"),
                checklist_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "checklist.complete",
            "checklist_inspection",
            checklist_id,
            {"result": result, "inspection_id": inspection["id"], "defects": len(defect_ids)},
        )
    completed = get_checklist(db, checklist_id)
    completed["inspection"] = inspection
    return completed


def abandon_checklist(db: Database, *, actor: str, checklist_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="abandon reason")
    with db.transaction() as conn:
        checklist = _checklist_row(conn, checklist_id)
        require_status(
            checklist,
            ("in_progress",),
            f"checklist {checklist['reference']} is {checklist['status']};"
            " only an in-progress checklist can be abandoned",
            code="checklist_not_in_progress",
        )
        conn.execute(
            "UPDATE checklist_inspections SET status = 'abandoned', notes = ? WHERE id = ?",
            (clean_reason, checklist_id),
        )
        db.audit(
            conn,
            actor,
            "checklist.abandon",
            "checklist_inspection",
            checklist_id,
            {"reason": clean_reason},
        )
        return _checklist_row(conn, checklist_id)
