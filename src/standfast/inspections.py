"""Statutory scaffold inspections and their defects.

A scaffold in use must be inspected at least every seven days. Standfast
models that cycle directly:

* Recording an inspection sets ``next_due_date`` seven days after
  ``inspected_on``. It may be brought forward (a failed scaffold is
  re-inspected sooner) with a recorded reason, but never pushed beyond
  the seven-day statutory maximum.
* A ``fail`` must name at least one defect; a ``pass`` cannot carry a
  major or critical defect. The record has to explain itself.
* Defects are tracked open/resolved with severity. A hire cannot close
  while a critical defect is open (enforced in
  :func:`standfast.hires.close_hire`).
* The due report covers every on-hire hire: those whose latest inspection
  is due or overdue, and those never inspected at all, which are due
  from their start date (inspection before first use).
* Recording an inspection, or resolving a defect, reassesses the
  hire's scaffold tags in the same transaction (see
  :mod:`standfast.scaffold_tags`).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.scaffold_tags import reassess_hire_tags
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import optional_text, require_actor, require_choice, require_text

INSPECTION_RESULTS = ("pass", "fail", "advisory")
DEFECT_SEVERITIES = ("minor", "major", "critical")
STATUTORY_INTERVAL_DAYS = 7


def _inspection_row(conn: sqlite3.Connection, inspection_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT i.*, h.reference AS hire_reference FROM inspections i"
        " JOIN hires h ON h.id = i.hire_id WHERE i.id = ?",
        (inspection_id,),
    )
    if row is None:
        raise NotFoundError(
            f"inspection {inspection_id} does not exist", code="inspection_not_found"
        )
    row["defects"] = fetch_all(
        conn,
        "SELECT * FROM inspection_defects WHERE inspection_id = ?"
        " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'major' THEN 1 ELSE 2 END, id",
        (inspection_id,),
    )
    row["open_defect_count"] = sum(1 for d in row["defects"] if d["status"] == "open")
    return row


def record_inspection(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    inspected_on: date,
    result: str,
    defects: Sequence[tuple[str, str]] = (),
    next_due_date: date | None = None,
    override_reason: str | None = None,
    notes: str | None = None,
    job_id: int | None = None,
) -> Row:
    """Record an inspection of an on-hire hire, with any defects found.

    ``defects`` are ``(description, severity)`` pairs. The inspector is
    the actor, recorded both on the inspection and in the audit trail.
    """
    actor = require_actor(actor)
    clean_result = require_choice(result, INSPECTION_RESULTS, field="inspection result")
    clean_defects = [
        (
            require_text(description, field="defect description"),
            require_choice(severity, DEFECT_SEVERITIES, field="defect severity"),
        )
        for description, severity in defects
    ]
    if inspected_on > date.today():
        raise ValidationError(
            f"inspection date {inspected_on.isoformat()} is in the future",
            code="inspection_date_future",
        )
    if clean_result == "fail" and not clean_defects:
        raise ValidationError(
            "a failed inspection must record at least one defect",
            code="inspection_fail_no_defects",
        )
    if clean_result == "pass" and any(
        severity in ("major", "critical") for _, severity in clean_defects
    ):
        raise ValidationError(
            "a passed inspection cannot carry a major or critical defect; "
            "record advisory or fail instead",
            code="inspection_pass_with_serious_defect",
        )
    statutory_due = inspected_on + timedelta(days=STATUTORY_INTERVAL_DAYS)
    clean_override = optional_text(override_reason, field="override reason")
    if next_due_date is None:
        if clean_override is not None:
            raise ValidationError(
                "an override reason needs an explicit next due date",
                code="inspection_override_without_date",
            )
        due = statutory_due
    else:
        if clean_override is None:
            raise ValidationError(
                "bringing the next inspection forward needs a reason",
                code="inspection_override_reason_required",
            )
        if next_due_date <= inspected_on:
            raise ValidationError(
                f"next due date {next_due_date.isoformat()} must be after the "
                f"inspection date {inspected_on.isoformat()}",
                code="inspection_due_not_after_inspection",
            )
        if next_due_date > statutory_due:
            raise ValidationError(
                f"next due date {next_due_date.isoformat()} is beyond the "
                f"seven-day statutory maximum {statutory_due.isoformat()}",
                code="inspection_due_beyond_statutory",
            )
        due = next_due_date
    with db.transaction() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        if hire["status"] != "on_hire":
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; inspections need an on-hire hire",
                code="inspection_hire_not_on_hire",
            )
        cursor = conn.execute(
            "INSERT INTO inspections (hire_id, job_id, inspector, inspected_on, result,"
            " next_due_date, override_reason, notes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hire_id,
                job_id,
                actor,
                inspected_on.isoformat(),
                clean_result,
                due.isoformat(),
                clean_override,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        inspection_id = int(cursor.lastrowid or 0)
        for description, severity in clean_defects:
            conn.execute(
                "INSERT INTO inspection_defects (inspection_id, description, severity,"
                " created_at) VALUES (?, ?, ?, ?)",
                (inspection_id, description, severity, db.now_iso()),
            )
        reassess_hire_tags(conn, db, hire_id=hire_id, as_of=inspected_on, actor=actor)
        db.audit(
            conn,
            actor,
            "inspection.record",
            "inspection",
            inspection_id,
            {
                "hire_id": hire_id,
                "hire_reference": hire["reference"],
                "result": clean_result,
                "next_due_date": due.isoformat(),
                "defects": len(clean_defects),
                "job_id": job_id,
            },
        )
        return _inspection_row(conn, inspection_id)


def resolve_defect(db: Database, *, actor: str, defect_id: int, note: str | None = None) -> Row:
    """Mark a defect resolved; resolving twice is a state error."""
    actor = require_actor(actor)
    clean_note = optional_text(note, field="resolution note")
    with db.transaction() as conn:
        defect = fetch_one(conn, "SELECT * FROM inspection_defects WHERE id = ?", (defect_id,))
        if defect is None:
            raise NotFoundError(f"defect {defect_id} does not exist", code="defect_not_found")
        if defect["status"] != "open":
            raise StateError(
                f"defect {defect_id} is already {defect['status']}",
                code="defect_not_open",
            )
        conn.execute(
            "UPDATE inspection_defects SET status = 'resolved', resolved_at = ?,"
            " resolved_by = ?, resolution_note = ? WHERE id = ?",
            (db.now_iso(), actor, clean_note, defect_id),
        )
        inspection = fetch_required(
            conn, "SELECT hire_id FROM inspections WHERE id = ?", (defect["inspection_id"],)
        )
        reassess_hire_tags(
            conn, db, hire_id=int(inspection["hire_id"]), as_of=date.today(), actor=actor
        )
        db.audit(
            conn,
            actor,
            "inspection.defect_resolve",
            "inspection",
            int(defect["inspection_id"]),
            {"defect_id": defect_id, "severity": defect["severity"]},
        )
        updated = fetch_required(
            conn, "SELECT * FROM inspection_defects WHERE id = ?", (defect_id,)
        )
    return updated


def list_inspections(db: Database, *, hire_id: int) -> list[Row]:
    """Full inspection history for a hire, oldest first, defects included."""
    with db.read() as conn:
        hire = fetch_one(conn, "SELECT id FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        rows = fetch_all(
            conn,
            "SELECT id FROM inspections WHERE hire_id = ? ORDER BY inspected_on, id",
            (hire_id,),
        )
        return [_inspection_row(conn, int(row["id"])) for row in rows]


def open_critical_defects(conn: sqlite3.Connection, hire_id: int) -> list[Row]:
    """Open critical defects on a hire, across all its inspections."""
    return fetch_all(
        conn,
        "SELECT d.* FROM inspection_defects d"
        " JOIN inspections i ON i.id = d.inspection_id"
        " WHERE i.hire_id = ? AND d.severity = 'critical' AND d.status = 'open'"
        " ORDER BY d.id",
        (hire_id,),
    )


def inspection_due(db: Database, *, as_of: date, within_days: int = 0) -> list[Row]:
    """On-hire hires whose next inspection is due by ``as_of + within_days``.

    A hire never inspected is due from its start date. ``days_overdue`` is
    negative for inspections due inside the lookahead window but not yet
    overdue. Most overdue first.
    """
    if within_days < 0:
        raise ValidationError("within-days must not be negative", code="int_negative")
    horizon = as_of + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT h.id AS hire_id, h.reference AS hire_reference,"
            " c.name AS customer_name, h.start_date,"
            " latest.inspected_on AS last_inspected_on,"
            " latest.result AS last_result,"
            " COALESCE(latest.next_due_date, h.start_date) AS next_due_date,"
            " (SELECT COUNT(*) FROM inspection_defects d"
            "   JOIN inspections i ON i.id = d.inspection_id"
            "   WHERE i.hire_id = h.id AND d.status = 'open') AS open_defects,"
            " (SELECT COUNT(*) FROM inspection_defects d"
            "   JOIN inspections i ON i.id = d.inspection_id"
            "   WHERE i.hire_id = h.id AND d.status = 'open'"
            "     AND d.severity = 'critical') AS open_critical_defects"
            " FROM hires h"
            " JOIN customers c ON c.id = h.customer_id"
            " LEFT JOIN inspections latest ON latest.id = ("
            "   SELECT id FROM inspections WHERE hire_id = h.id"
            "   ORDER BY inspected_on DESC, id DESC LIMIT 1)"
            " WHERE h.status = 'on_hire'"
            "   AND COALESCE(latest.next_due_date, h.start_date) <= ?"
            " ORDER BY next_due_date, h.id",
            (horizon.isoformat(),),
        )
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["next_due_date"]))).days
        row["never_inspected"] = row["last_inspected_on"] is None
    return rows


def assert_no_open_critical_defects(conn: sqlite3.Connection, hire: Row) -> None:
    """Guard used before closing a hire: critical defects block closure."""
    critical = open_critical_defects(conn, int(hire["id"]))
    if critical:
        raise ConflictError(
            f"hire {hire['reference']} has {len(critical)} open critical "
            "defect(s) and cannot close until they are resolved",
            code="open_critical_defects",
        )
