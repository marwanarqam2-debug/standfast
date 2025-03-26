"""Scaffold tags: the green/amber/red card on an erected scaffold.

The colour is derived, never chosen: it is a reading of the
hire's latest statutory inspection and its open defects on the
assessment date, so a tag cannot say green over a scaffold the
inspection record condemns.

* **red** -- do not use: an open critical defect, a failed latest
  inspection, an inspection overdue on an on-hire hire, or no
  inspection at all once the hire has started.
* **amber** -- use with caution: an open major defect, minor
  defects still open after a pass, an inspection due within the
  configured window (``tags.amber_due_within_days``, default two
  days), or no inspection yet on a hire that has not started.
* **green** -- latest inspection passed, nothing serious open,
  next inspection not due within that window.

Issuing or reassessing a tag stores the derived colour and the
reasons behind it, and appends a history row; history is never
rewritten. Recording an inspection or resolving a defect
reassesses the hire's active tags in the same transaction, so
the card never lags the record that condemns or clears it.
While any active tag on a hire is red, starting a job on that
hire is refused (:func:`check_tag_gate`).
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

TAG_KINDS = ("green", "amber", "red")
TAG_STATUSES = ("active", "retired")
AMBER_DUE_WITHIN_DAYS = 2

_TAG_SELECT = (
    "SELECT t.*, h.reference AS hire_reference, h.status AS hire_status,"
    " c.name AS customer_name, s.name AS site_name"
    " FROM scaffold_tags t"
    " JOIN hires h ON h.id = t.hire_id"
    " JOIN customers c ON c.id = h.customer_id"
    " LEFT JOIN sites s ON s.id = t.site_id"
)


def derive_tag_kind(
    conn: sqlite3.Connection, hire_id: int, *, as_of: date
) -> tuple[str, list[str]]:
    """The colour the inspection record supports on ``as_of``.

    Returns ``(kind, reasons)``; every reason that applies is
    named, worst first, so the card explains itself.
    """
    amber_window = AMBER_DUE_WITHIN_DAYS
    setting = fetch_all(conn, "SELECT value FROM settings WHERE key = 'tags.amber_due_within_days'")
    if setting:
        amber_window = int(setting[0]["value"])
    hire = require_row(
        conn,
        "SELECT * FROM hires WHERE id = ?",
        (hire_id,),
        f"hire {hire_id} does not exist",
        code="hire_not_found",
    )
    latest = fetch_all(
        conn,
        "SELECT * FROM inspections WHERE hire_id = ? AND inspected_on <= ?"
        " ORDER BY inspected_on DESC, id DESC LIMIT 1",
        (hire_id, as_of.isoformat()),
    )
    defects = fetch_all(
        conn,
        "SELECT d.severity, COUNT(*) AS n FROM inspection_defects d"
        " JOIN inspections i ON i.id = d.inspection_id"
        " WHERE i.hire_id = ? AND d.status = 'open' GROUP BY d.severity",
        (hire_id,),
    )
    open_by_severity = {str(row["severity"]): int(row["n"]) for row in defects}
    red: list[str] = []
    amber: list[str] = []
    if open_by_severity.get("critical"):
        red.append(f"{open_by_severity['critical']} open critical defect(s)")
    if not latest:
        if str(hire["status"]) == "on_hire" and str(hire["start_date"]) < as_of.isoformat():
            red.append(f"no inspection recorded since hire start {hire['start_date']}")
        else:
            amber.append("no inspection recorded yet")
    else:
        inspection = latest[0]
        if str(inspection["result"]) == "fail":
            red.append(f"latest inspection {inspection['inspected_on']} failed")
        due = date.fromisoformat(str(inspection["next_due_date"]))
        if due < as_of and str(hire["status"]) == "on_hire":
            red.append(f"inspection overdue since {due.isoformat()}")
        elif 0 <= (due - as_of).days <= amber_window:
            amber.append(f"inspection due {due.isoformat()}")
    if open_by_severity.get("major"):
        amber.append(f"{open_by_severity['major']} open major defect(s)")
    if open_by_severity.get("minor"):
        amber.append(f"{open_by_severity['minor']} open minor defect(s)")
    if red:
        return "red", red + amber
    if amber:
        return "amber", amber
    return "green", ["latest inspection passed; nothing serious open"]


def _tag_row(conn: sqlite3.Connection, tag_id: int) -> Row:
    return require_row(
        conn,
        _TAG_SELECT + " WHERE t.id = ?",
        (tag_id,),
        f"scaffold tag {tag_id} does not exist",
        code="scaffold_tag_not_found",
    )


def _record_assessment(
    conn: sqlite3.Connection,
    db: Database,
    *,
    tag_id: int,
    kind: str,
    reasons: list[str],
    assessed_on: date,
    actor: str,
) -> None:
    conn.execute(
        "INSERT INTO scaffold_tag_history (tag_id, kind, reason, assessed_on,"
        " assessed_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (tag_id, kind, "; ".join(reasons), assessed_on.isoformat(), actor, db.now_iso()),
    )


def create_tag(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    label: str,
    issued_on: date,
) -> Row:
    """Hang a tag on one structure of a hire; colour is derived."""
    actor = require_actor(actor)
    clean_label = require_text(label, field="tag label")
    with db.transaction() as conn:
        hire = require_row(
            conn,
            "SELECT * FROM hires WHERE id = ?",
            (hire_id,),
            f"hire {hire_id} does not exist",
            code="hire_not_found",
        )
        if str(hire["status"]) in ("closed", "cancelled"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; it cannot be tagged",
                code="scaffold_tag_hire_closed",
            )
        duplicate = fetch_all(
            conn,
            "SELECT id FROM scaffold_tags WHERE hire_id = ? AND label = ? AND status = 'active'",
            (hire_id, clean_label),
        )
        if duplicate:
            raise ConflictError(
                f"hire {hire['reference']} already has an active tag labelled {clean_label!r}",
                code="scaffold_tag_exists",
            )
        kind, reasons = derive_tag_kind(conn, hire_id, as_of=issued_on)
        cursor = conn.execute(
            "INSERT INTO scaffold_tags (reference, hire_id, site_id, label,"
            " current_kind, current_reason, issued_on, issued_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hire_id,
                hire["site_id"],
                clean_label,
                kind,
                "; ".join(reasons),
                issued_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        tag_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "scaffold_tags", tag_id, "TAG")
        _record_assessment(
            conn, db, tag_id=tag_id, kind=kind, reasons=reasons, assessed_on=issued_on, actor=actor
        )
        db.audit(
            conn,
            actor,
            "scaffold_tag.create",
            "scaffold_tag",
            tag_id,
            {"reference": reference, "hire_id": hire_id, "kind": kind},
        )
        return _tag_row(conn, tag_id)


def get_tag(db: Database, tag_id: int) -> Row:
    with db.read() as conn:
        tag = _tag_row(conn, tag_id)
        tag["history"] = fetch_all(
            conn,
            "SELECT * FROM scaffold_tag_history WHERE tag_id = ? ORDER BY assessed_on, id",
            (tag_id,),
        )
    return tag


def list_tags(
    db: Database,
    *,
    status: str | None = None,
    kind: str | None = None,
    hire_id: int | None = None,
    site_id: int | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, TAG_STATUSES, field="tag status")
    if kind is not None:
        require_choice(kind, TAG_KINDS, field="tag kind")
    return filtered_rows(
        db,
        _TAG_SELECT,
        filters={
            "t.status = ?": status,
            "t.current_kind = ?": kind,
            "t.hire_id = ?": hire_id,
            "t.site_id = ?": site_id,
        },
        suffix=" ORDER BY CASE t.current_kind WHEN 'red' THEN 0"
        " WHEN 'amber' THEN 1 ELSE 2 END, t.id",
    )


def reassess_tag(db: Database, *, actor: str, tag_id: int, as_of: date) -> Row:
    """Re-derive one active tag's colour and append history."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        tag = _tag_row(conn, tag_id)
        require_status(
            tag,
            ("active",),
            f"tag {tag['reference']} is {tag['status']}; only active tags reassess",
            code="scaffold_tag_transition_invalid",
        )
        kind, reasons = derive_tag_kind(conn, int(tag["hire_id"]), as_of=as_of)
        conn.execute(
            "UPDATE scaffold_tags SET current_kind = ?, current_reason = ? WHERE id = ?",
            (kind, "; ".join(reasons), tag_id),
        )
        _record_assessment(
            conn, db, tag_id=tag_id, kind=kind, reasons=reasons, assessed_on=as_of, actor=actor
        )
        db.audit(
            conn,
            actor,
            "scaffold_tag.reassess",
            "scaffold_tag",
            tag_id,
            {"from": tag["current_kind"], "to": kind, "as_of": as_of.isoformat()},
        )
        updated = _tag_row(conn, tag_id)
        updated["previous_kind"] = tag["current_kind"]
        updated["changed"] = str(tag["current_kind"]) != kind
        return updated


def reassess_all_tags(db: Database, *, actor: str, as_of: date) -> Row:
    """Reassess every active tag; counts by resulting colour."""
    actor = require_actor(actor)
    with db.read() as conn:
        ids = [
            int(row["id"])
            for row in fetch_all(
                conn, "SELECT id FROM scaffold_tags WHERE status = 'active' ORDER BY id"
            )
        ]
    counts = {"green": 0, "amber": 0, "red": 0, "changed": 0, "assessed": 0}
    for tag_id in ids:
        result = reassess_tag(db, actor=actor, tag_id=tag_id, as_of=as_of)
        counts[str(result["current_kind"])] += 1
        counts["assessed"] += 1
        if result["changed"]:
            counts["changed"] += 1
    return {"as_of": as_of.isoformat(), **counts}


def retire_tag(
    db: Database, *, actor: str, tag_id: int, retired_on: date, reason: str | None = None
) -> Row:
    """Take the card down (structure dismantled); history stays."""
    actor = require_actor(actor)
    clean_reason = optional_text(reason, field="retire reason")
    with db.transaction() as conn:
        tag = _tag_row(conn, tag_id)
        require_status(
            tag,
            ("active",),
            f"tag {tag['reference']} is already {tag['status']}",
            code="scaffold_tag_transition_invalid",
        )
        if retired_on.isoformat() < str(tag["issued_on"]):
            raise ConflictError(
                f"retire date {retired_on.isoformat()} is before the tag was"
                f" issued {tag['issued_on']}",
                code="scaffold_tag_retire_before_issue",
            )
        conn.execute(
            "UPDATE scaffold_tags SET status = 'retired', retired_on = ?,"
            " retired_by = ?, retire_reason = ? WHERE id = ?",
            (retired_on.isoformat(), actor, clean_reason, tag_id),
        )
        db.audit(
            conn,
            actor,
            "scaffold_tag.retire",
            "scaffold_tag",
            tag_id,
            {"reference": tag["reference"], "reason": clean_reason},
        )
        return _tag_row(conn, tag_id)


def tag_report(db: Database, *, as_of: date) -> Row:
    """Active tags by colour, with every red tag named.

    Colours are as last assessed; ``stale`` counts active tags
    whose latest assessment predates ``as_of`` so a report reader
    knows the reading may have moved.
    """
    with db.read() as conn:
        counts = fetch_all(
            conn,
            "SELECT current_kind, COUNT(*) AS n FROM scaffold_tags"
            " WHERE status = 'active' GROUP BY current_kind",
        )
        red = fetch_all(
            conn,
            _TAG_SELECT + " WHERE t.status = 'active' AND t.current_kind = 'red' ORDER BY t.id",
        )
        stale = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM scaffold_tags t WHERE t.status = 'active'"
            " AND COALESCE((SELECT MAX(h.assessed_on) FROM scaffold_tag_history h"
            "               WHERE h.tag_id = t.id), t.issued_on) < ?",
            (as_of.isoformat(),),
        )
    by_kind = {kind: 0 for kind in TAG_KINDS}
    for row in counts:
        by_kind[str(row["current_kind"])] = int(row["n"])
    return {
        "as_of": as_of.isoformat(),
        "active_by_kind": by_kind,
        "active_total": sum(by_kind.values()),
        "stale_assessments": int(stale[0]["n"]),
        "red_tags": red,
    }


def check_tag_gate(conn: sqlite3.Connection, hire_id: int | None) -> None:
    """Refuse work on a hire carrying an active red tag.

    The stored colour is the gate: it changes only through an
    assessment, so the person who reassessed owns the reading.
    """
    if hire_id is None:
        return
    red = fetch_all(
        conn,
        "SELECT reference, label, current_reason FROM scaffold_tags"
        " WHERE hire_id = ? AND status = 'active' AND current_kind = 'red'"
        " ORDER BY id",
        (hire_id,),
    )
    if red:
        named = "; ".join(
            f"{row['reference']} ({row['label']}): {row['current_reason']}" for row in red
        )
        raise ConflictError(
            f"scaffold is red-tagged do-not-use: {named}",
            code="scaffold_tag_red",
        )


def reassess_hire_tags(
    conn: sqlite3.Connection,
    db: Database,
    *,
    hire_id: int,
    as_of: date,
    actor: str,
) -> int:
    """Reassess a hire's active tags inside the caller's transaction.

    Called when the inspection record moves (inspection recorded,
    defect resolved). A history row is appended only when the
    colour or its reasons actually change, so routine inspections
    that confirm green do not flood the card's history. Returns
    how many tags changed.
    """
    tags = fetch_all(
        conn,
        "SELECT id, current_kind, current_reason FROM scaffold_tags"
        " WHERE hire_id = ? AND status = 'active' ORDER BY id",
        (hire_id,),
    )
    if not tags:
        return 0
    kind, reasons = derive_tag_kind(conn, hire_id, as_of=as_of)
    reason_text = "; ".join(reasons)
    changed = 0
    for tag in tags:
        if str(tag["current_kind"]) == kind and str(tag["current_reason"]) == reason_text:
            continue
        conn.execute(
            "UPDATE scaffold_tags SET current_kind = ?, current_reason = ? WHERE id = ?",
            (kind, reason_text, int(tag["id"])),
        )
        _record_assessment(
            conn,
            db,
            tag_id=int(tag["id"]),
            kind=kind,
            reasons=reasons,
            assessed_on=as_of,
            actor=actor,
        )
        db.audit(
            conn,
            actor,
            "scaffold_tag.reassess",
            "scaffold_tag",
            int(tag["id"]),
            {"from": tag["current_kind"], "to": kind, "as_of": as_of.isoformat()},
        )
        changed += 1
    return changed
