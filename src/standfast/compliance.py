"""Compliance calendar: dated obligations with an owner.

Insurance renewals, crew certifications, maintenance, statutory
inspections and policy reviews all share one shape -- something
must happen by a date, someone owns it, and it may recur. This
module is that shape. Obligations are manual (typed) or derived
(synced from expiries elsewhere, see
:mod:`standfast.compliance_derived`); both live in one list so the
calendar answers "what is overdue and whose is it" in one query.

Completing a recurring obligation spawns the next occurrence due
``recurrence_months`` after the *due* date, not the completion
date: a policy renewed late does not drift its anniversary, and a
next occurrence already past due says so plainly.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.dates import add_months
from standfast.errors import StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import optional_text, require_actor, require_choice, require_text

OBLIGATION_KINDS = (
    "insurance",
    "certification",
    "maintenance",
    "inspection",
    "policy_review",
)
OBLIGATION_STATUSES = ("open", "completed", "cancelled")


def _decorate(row: Row, as_of: date) -> Row:
    due = date.fromisoformat(str(row["due_on"]))
    row["days_remaining"] = (due - as_of).days
    if row["status"] != "open":
        row["state"] = row["status"]
    elif due < as_of:
        row["state"] = "overdue"
    elif (due - as_of).days <= int(row["warning_days"]):
        row["state"] = "due_soon"
    else:
        row["state"] = "open"
    return row


def obligation_row(conn: sqlite3.Connection, obligation_id: int, *, as_of: date) -> Row:
    row = require_row(
        conn,
        "SELECT * FROM compliance_obligations WHERE id = ?",
        (obligation_id,),
        f"compliance obligation {obligation_id} does not exist",
        code="compliance_obligation_not_found",
    )
    return _decorate(row, as_of)


def _insert_obligation(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    kind: str,
    title: str,
    owner: str,
    due_on: date,
    recurrence_months: int | None,
    warning_days: int,
    source_type: str,
    source_key: str | None,
    entity_type: str | None,
    entity_id: int | None,
    parent_obligation_id: int | None,
    notes: str | None,
) -> int:
    cursor = conn.execute(
        "INSERT INTO compliance_obligations (reference, kind, title, owner, due_on,"
        " recurrence_months, warning_days, source_type, source_key, entity_type,"
        " entity_id, parent_obligation_id, notes, created_by, created_at)"
        " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            kind,
            title,
            owner,
            due_on.isoformat(),
            recurrence_months,
            warning_days,
            source_type,
            source_key,
            entity_type,
            entity_id,
            parent_obligation_id,
            notes,
            actor,
            db.now_iso(),
        ),
    )
    obligation_id = int(cursor.lastrowid or 0)
    assign_reference(conn, "compliance_obligations", obligation_id, "CMP")
    return obligation_id


def create_obligation(
    db: Database,
    *,
    actor: str,
    kind: str,
    title: str,
    owner: str,
    due_on: date,
    recurrence_months: int | None = None,
    warning_days: int = 30,
    notes: str | None = None,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, OBLIGATION_KINDS, field="obligation kind")
    clean_title = require_text(title, field="obligation title")
    clean_owner = require_text(owner, field="obligation owner", max_length=120)
    if recurrence_months is not None and recurrence_months <= 0:
        raise ValidationError(
            f"recurrence must be positive months: {recurrence_months}",
            code="compliance_recurrence_invalid",
        )
    if warning_days < 0:
        raise ValidationError(
            f"warning days cannot be negative: {warning_days}",
            code="compliance_warning_invalid",
        )
    with db.transaction() as conn:
        obligation_id = _insert_obligation(
            conn,
            db,
            actor=actor,
            kind=clean_kind,
            title=clean_title,
            owner=clean_owner,
            due_on=due_on,
            recurrence_months=recurrence_months,
            warning_days=warning_days,
            source_type="manual",
            source_key=None,
            entity_type=None,
            entity_id=None,
            parent_obligation_id=None,
            notes=optional_text(notes, field="notes"),
        )
        db.audit(
            conn,
            actor=actor,
            action="compliance.create",
            entity_type="compliance_obligation",
            entity_id=obligation_id,
            detail={"kind": clean_kind, "due_on": due_on.isoformat(), "owner": clean_owner},
        )
        return obligation_row(conn, obligation_id, as_of=as_of or date.today())


def get_obligation(db: Database, obligation_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return obligation_row(conn, obligation_id, as_of=as_of or date.today())


def list_obligations(
    db: Database,
    *,
    kind: str | None = None,
    owner: str | None = None,
    status: str | None = None,
    due_before: date | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if kind is not None:
        clauses.append("kind = ?")
        params.append(require_choice(kind, OBLIGATION_KINDS, field="obligation kind"))
    if owner is not None:
        clauses.append("owner = ?")
        params.append(require_text(owner, field="obligation owner", max_length=120))
    if status is not None:
        clauses.append("status = ?")
        params.append(require_choice(status, OBLIGATION_STATUSES, field="obligation status"))
    if due_before is not None:
        clauses.append("due_on <= ?")
        params.append(due_before.isoformat())
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            f"SELECT * FROM compliance_obligations{where} ORDER BY due_on, id",  # noqa: S608
            tuple(params),
        )
    effective = as_of or date.today()
    return [_decorate(row, effective) for row in rows]


def complete_obligation(
    db: Database,
    *,
    actor: str,
    obligation_id: int,
    notes: str | None = None,
    as_of: date | None = None,
) -> Row:
    """Complete an open obligation; spawn the next if it recurs."""
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        row = obligation_row(conn, obligation_id, as_of=effective)
        if row["status"] != "open":
            raise StateError(
                f"obligation {row['reference']} is {row['status']}, not open",
                code="compliance_not_open",
            )
        conn.execute(
            "UPDATE compliance_obligations SET status = 'completed', completed_by = ?,"
            " completed_at = ?, completion_notes = ? WHERE id = ?",
            (actor, db.now_iso(), optional_text(notes, field="completion notes"), obligation_id),
        )
        next_id: int | None = None
        if row["recurrence_months"] is not None:
            next_due = add_months(
                date.fromisoformat(str(row["due_on"])), int(row["recurrence_months"])
            )
            next_id = _insert_obligation(
                conn,
                db,
                actor=actor,
                kind=str(row["kind"]),
                title=str(row["title"]),
                owner=str(row["owner"]),
                due_on=next_due,
                recurrence_months=int(row["recurrence_months"]),
                warning_days=int(row["warning_days"]),
                source_type="manual",
                source_key=None,
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                parent_obligation_id=obligation_id,
                notes=row["notes"],
            )
        db.audit(
            conn,
            actor=actor,
            action="compliance.complete",
            entity_type="compliance_obligation",
            entity_id=obligation_id,
            detail={"next_obligation_id": next_id},
        )
        completed = obligation_row(conn, obligation_id, as_of=effective)
        completed["next_obligation"] = (
            obligation_row(conn, next_id, as_of=effective) if next_id is not None else None
        )
        return completed


def cancel_obligation(
    db: Database,
    *,
    actor: str,
    obligation_id: int,
    reason: str,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    effective = as_of or date.today()
    with db.transaction() as conn:
        row = obligation_row(conn, obligation_id, as_of=effective)
        if row["status"] != "open":
            raise StateError(
                f"obligation {row['reference']} is {row['status']}, not open",
                code="compliance_not_open",
            )
        conn.execute(
            "UPDATE compliance_obligations SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, obligation_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="compliance.cancel",
            entity_type="compliance_obligation",
            entity_id=obligation_id,
            detail={"reason": clean_reason},
        )
        return obligation_row(conn, obligation_id, as_of=effective)
