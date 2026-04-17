"""Multi-site programmes: one customer's phases across sites.

A programme is a plan, not a contract: phases carry planned
starts and durations, link optionally to the hire or job that
executes them, and record actuals as work happens. Dependencies
and the critical path live in :mod:`standfast.programme_schedule`.
Lifecycle rules are strict -- activation needs at least one
phase, completion needs every phase settled -- because a
programme that can complete over open phases reports fiction.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row, transition_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_not_before,
    require_text,
)

PROGRAMME_STATUSES = ("draft", "active", "completed", "cancelled")
PHASE_STATUSES = ("planned", "in_progress", "completed", "cancelled")
LIVE_PROGRAMME_STATUSES = ("draft", "active")

_PROGRAMME_SELECT = (
    "SELECT p.*, c.name AS customer_name FROM programmes p JOIN customers c ON c.id = p.customer_id"
)
_PHASE_SELECT = (
    "SELECT ph.*, s.name AS site_name, h.reference AS hire_reference,"
    " j.reference AS job_reference FROM programme_phases ph"
    " LEFT JOIN sites s ON s.id = ph.site_id"
    " LEFT JOIN hires h ON h.id = ph.hire_id"
    " LEFT JOIN jobs j ON j.id = ph.job_id"
)


def programme_row(conn: sqlite3.Connection, programme_id: int) -> Row:
    return require_row(
        conn,
        _PROGRAMME_SELECT + " WHERE p.id = ?",
        (programme_id,),
        f"programme {programme_id} does not exist",
        code="programme_not_found",
    )


def phase_row(conn: sqlite3.Connection, phase_id: int) -> Row:
    return require_row(
        conn,
        _PHASE_SELECT + " WHERE ph.id = ?",
        (phase_id,),
        f"programme phase {phase_id} does not exist",
        code="programme_phase_not_found",
    )


def create_programme(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    title: str,
    starts_on: date,
    target_end_on: date,
    notes: str | None = None,
) -> Row:
    """Create a draft programme for an existing, unclosed customer."""
    actor = require_actor(actor)
    clean_title = require_text(title, field="programme title")
    if target_end_on < starts_on:
        raise ValidationError(
            "target end is before the programme start",
            code="programme_dates_invalid",
        )
    with db.transaction() as conn:
        customer = require_row(
            conn,
            "SELECT * FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        if customer["status"] == "closed":
            raise StateError(
                f"customer {customer['name']} is closed; programmes need a live customer",
                code="programme_customer_closed",
            )
        cursor = conn.execute(
            "INSERT INTO programmes (reference, customer_id, title, starts_on,"
            " target_end_on, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                clean_title,
                starts_on.isoformat(),
                target_end_on.isoformat(),
                optional_text(notes, field="programme notes"),
                actor,
                db.now_iso(),
            ),
        )
        programme_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "programmes", programme_id, "PRG")
        db.audit(
            conn,
            actor,
            "programme.create",
            "programme",
            programme_id,
            {"reference": reference, "customer_id": customer_id, "title": clean_title},
        )
        return programme_row(conn, programme_id)


def list_programmes(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, PROGRAMME_STATUSES, field="programme status")
    return filtered_rows(
        db,
        _PROGRAMME_SELECT,
        filters={"p.status = ?": status, "p.customer_id = ?": customer_id},
        suffix=" ORDER BY p.starts_on, p.id",
    )


def get_programme(db: Database, programme_id: int) -> Row:
    with db.read() as conn:
        programme = programme_row(conn, programme_id)
        programme["phases"] = fetch_all(
            conn,
            _PHASE_SELECT + " WHERE ph.programme_id = ? ORDER BY ph.planned_start_on, ph.id",
            (programme_id,),
        )
        programme["dependencies"] = fetch_all(
            conn,
            "SELECT d.phase_id, d.depends_on_phase_id, d.lag_days"
            " FROM programme_phase_dependencies d"
            " JOIN programme_phases ph ON ph.id = d.phase_id"
            " WHERE ph.programme_id = ? ORDER BY d.phase_id, d.depends_on_phase_id",
            (programme_id,),
        )
        return programme


def activate_programme(db: Database, *, actor: str, programme_id: int) -> Row:
    """Activate a draft programme that has at least one live phase."""
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        phases = conn.execute(
            "SELECT COUNT(*) FROM programme_phases"
            " WHERE programme_id = ? AND status != 'cancelled'",
            (programme_id,),
        ).fetchone()[0]
        if not phases:
            raise StateError(
                f"programme {row['reference']} has no live phases to activate",
                code="programme_no_phases",
            )

    return transition_row(
        db,
        actor,
        "programmes",
        programme_id,
        programme_row,
        ("draft",),
        {"status": "active"},
        action="programme.activate",
        entity_type="programme",
        code="programme_transition_invalid",
        message=lambda row: f"programme {row['reference']} is {row['status']} and cannot activate",
        guard=guard,
    )


def complete_programme(db: Database, *, actor: str, programme_id: int, completed_on: date) -> Row:
    """Complete an active programme once every phase is settled."""
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        open_phases = conn.execute(
            "SELECT COUNT(*) FROM programme_phases WHERE programme_id = ?"
            " AND status IN ('planned', 'in_progress')",
            (programme_id,),
        ).fetchone()[0]
        if open_phases:
            raise StateError(
                f"programme {row['reference']} still has {open_phases} open phase(s)",
                code="programme_phases_open",
            )
        require_date_not_before(
            completed_on,
            row["starts_on"],
            "completion is before the programme start",
            code="programme_dates_invalid",
        )

    return transition_row(
        db,
        actor,
        "programmes",
        programme_id,
        programme_row,
        ("active",),
        {"status": "completed", "completed_on": completed_on.isoformat()},
        action="programme.complete",
        entity_type="programme",
        code="programme_transition_invalid",
        message=lambda row: f"programme {row['reference']} is {row['status']} and cannot complete",
        detail={"completed_on": completed_on.isoformat()},
        guard=guard,
    )


def cancel_programme(db: Database, *, actor: str, programme_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    return transition_row(
        db,
        actor,
        "programmes",
        programme_id,
        programme_row,
        LIVE_PROGRAMME_STATUSES,
        {"status": "cancelled", "cancel_reason": clean_reason},
        action="programme.cancel",
        entity_type="programme",
        code="programme_transition_invalid",
        message=lambda row: f"programme {row['reference']} is {row['status']}",
        detail={"reason": clean_reason},
    )
