"""Yard gate log: entries, exits, who is on site.

Recording a movement never blocks on the induction advisory: the
gate's job is to record truthfully, and a visitor whose escort
lacks a site induction is flagged in the result (``warnings``) for
a human to act on, not turned away by software that cannot see the
queue behind them. Double-entry of the same vehicle/visitor at the
same yard while a movement is still open is refused -- that is
almost always a missed exit, and the record should say so.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from standfast.dates import format_datetime
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text

GATE_KINDS = ("vehicle", "visitor")
GATE_PURPOSES = ("delivery", "collection", "visit", "work", "inspection", "other")

_SELECT = (
    "SELECT g.*, y.name AS yard_name, v.registration AS vehicle_registration"
    " FROM gate_movements g JOIN yards y ON y.id = g.yard_id"
    " LEFT JOIN vehicles v ON v.id = g.vehicle_id"
)


def _require(conn: sqlite3.Connection, table: str, row_id: int, label: str) -> Row:
    # Table names are fixed literals at the call sites below.
    row = fetch_one(conn, f"SELECT * FROM {table} WHERE id = ?", (row_id,))  # noqa: S608 - fixed table names
    if row is None:
        raise NotFoundError(f"{label} {row_id} does not exist", code=f"{label}_not_found")
    return row


def induction_advisory(
    conn: sqlite3.Connection, *, site_id: int | None, member_id: int | None, on: datetime
) -> Row:
    """Escort induction state for a site: valid/expired/missing/not_checked."""
    if site_id is None or member_id is None:
        return {"induction": "not_checked", "warnings": []}
    day = on.date().isoformat()
    row = fetch_one(
        conn,
        "SELECT MAX(expires_on) AS latest_expiry FROM site_inductions"
        " WHERE site_id = ? AND member_id = ? AND revoked_on IS NULL"
        " AND inducted_on <= ?",
        (site_id, member_id, day),
    )
    latest = row["latest_expiry"] if row else None
    if latest is None:
        state = "missing"
    elif str(latest) >= day:
        state = "valid"
    else:
        state = "expired"
    warnings = [] if state == "valid" else [f"escort induction for site {site_id} is {state}"]
    return {"induction": state, "induction_expires_on": latest, "warnings": warnings}


def record_entry(
    db: Database,
    *,
    actor: str,
    yard_id: int,
    kind: str,
    subject_name: str,
    entered_at: datetime,
    purpose: str = "visit",
    company: str | None = None,
    vehicle_id: int | None = None,
    member_id: int | None = None,
    delivery_id: int | None = None,
    job_id: int | None = None,
    site_id: int | None = None,
    host_name: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    kind = require_choice(kind, GATE_KINDS, field="gate kind")
    purpose = require_choice(purpose, GATE_PURPOSES, field="gate purpose")
    subject = require_text(subject_name, field="subject name")
    if kind == "visitor" and vehicle_id is not None:
        raise ValidationError(
            "a visitor movement has no fleet vehicle; use kind vehicle",
            code="gate_visitor_vehicle",
        )
    with db.transaction() as conn:
        _require(conn, "yards", yard_id, "yard")
        if vehicle_id is not None:
            _require(conn, "vehicles", vehicle_id, "vehicle")
        if member_id is not None:
            _require(conn, "crew_members", member_id, "member")
        if delivery_id is not None:
            _require(conn, "deliveries", delivery_id, "delivery")
        if job_id is not None:
            _require(conn, "jobs", job_id, "job")
        if site_id is not None:
            _require(conn, "sites", site_id, "site")
        open_movement = fetch_one(
            conn,
            "SELECT id FROM gate_movements WHERE yard_id = ? AND kind = ?"
            " AND subject_name = ? COLLATE NOCASE AND exited_at IS NULL",
            (yard_id, kind, subject),
        )
        if open_movement is not None:
            raise ConflictError(
                f"{subject} already has an open gate movement "
                f"(#{open_movement['id']}) at this yard; record the exit first",
                code="gate_already_on_site",
            )
        cursor = conn.execute(
            "INSERT INTO gate_movements (yard_id, kind, subject_name, company,"
            " vehicle_id, member_id, delivery_id, job_id, site_id, purpose,"
            " host_name, entered_at, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                yard_id,
                kind,
                subject,
                optional_text(company, field="company"),
                vehicle_id,
                member_id,
                delivery_id,
                job_id,
                site_id,
                purpose,
                optional_text(host_name, field="host name"),
                format_datetime(entered_at),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        movement_id = int(cursor.lastrowid or 0)
        advisory = induction_advisory(conn, site_id=site_id, member_id=member_id, on=entered_at)
        db.audit(
            conn,
            actor=actor,
            action="gate.entry",
            entity_type="gate_movement",
            entity_id=movement_id,
            detail={"kind": kind, "subject": subject, "induction": advisory["induction"]},
        )
    return {**get_movement(db, movement_id), **advisory}


def get_movement(db: Database, movement_id: int) -> Row:
    with db.read() as conn:
        row = fetch_one(conn, f"{_SELECT} WHERE g.id = ?", (movement_id,))
    if row is None:
        raise NotFoundError(
            f"gate movement {movement_id} does not exist", code="gate_movement_not_found"
        )
    return row


def record_exit(db: Database, *, actor: str, movement_id: int, exited_at: datetime) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM gate_movements WHERE id = ?", (movement_id,))
        if row is None:
            raise NotFoundError(
                f"gate movement {movement_id} does not exist", code="gate_movement_not_found"
            )
        if row["exited_at"] is not None:
            raise StateError("movement already has an exit recorded", code="gate_already_exited")
        if format_datetime(exited_at) < str(row["entered_at"]):
            raise ValidationError(
                f"exit {format_datetime(exited_at)} is before entry {row['entered_at']}",
                code="gate_exit_before_entry",
            )
        conn.execute(
            "UPDATE gate_movements SET exited_at = ? WHERE id = ?",
            (format_datetime(exited_at), movement_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="gate.exit",
            entity_type="gate_movement",
            entity_id=movement_id,
            detail={"exited_at": format_datetime(exited_at)},
        )
    return get_movement(db, movement_id)


def on_site(db: Database, *, yard_id: int | None = None) -> list[Row]:
    """Open movements: who/what is on site right now."""
    with db.read() as conn:
        return fetch_all(
            conn,
            f"{_SELECT} WHERE g.exited_at IS NULL"
            " AND (? IS NULL OR g.yard_id = ?) ORDER BY g.entered_at, g.id",
            (yard_id, yard_id),
        )


def list_movements(
    db: Database,
    *,
    yard_id: int | None = None,
    kind: str | None = None,
    from_at: datetime | None = None,
    to_at: datetime | None = None,
) -> list[Row]:
    if kind is not None:
        kind = require_choice(kind, GATE_KINDS, field="gate kind")
    start = format_datetime(from_at) if from_at else None
    end = format_datetime(to_at) if to_at else None
    with db.read() as conn:
        return fetch_all(
            conn,
            f"{_SELECT} WHERE (? IS NULL OR g.yard_id = ?)"
            " AND (? IS NULL OR g.kind = ?)"
            " AND (? IS NULL OR g.entered_at >= ?) AND (? IS NULL OR g.entered_at <= ?)"
            " ORDER BY g.entered_at, g.id",
            (yard_id, yard_id, kind, kind, start, start, end, end),
        )
