"""Yards and their storage locations: where stock physically sits.

A yard is a depot; a location is a bay, rack or quarantine area inside
it with a code the forklift driver can be sent to (``A1``, ``RACK-3``)
and an optional capacity in units. Component quantities per location
live in :mod:`standfast.yard_stock`; this module owns the places
themselves and the rules for taking them out of service: a yard with
stock on its shelves or live deliveries booked from it cannot close,
and a location holding stock cannot be blocked or closed.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_text,
)

YARD_STATUSES = ("active", "closed")
LOCATION_KINDS = ("bay", "rack", "quarantine")
LOCATION_STATUSES = ("active", "blocked", "closed")


# -- yards -------------------------------------------------------------------


def _yard_row(conn: sqlite3.Connection, yard_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT y.*, COUNT(DISTINCT l.id) AS location_count,"
        " COALESCE(SUM(cl.quantity), 0) AS units_stored"
        " FROM yards y"
        " LEFT JOIN yard_locations l ON l.yard_id = y.id"
        " LEFT JOIN component_locations cl ON cl.location_id = l.id"
        " WHERE y.id = ? GROUP BY y.id",
        (yard_id,),
    )
    if row is None:
        raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
    return row


def create_yard(
    db: Database,
    *,
    actor: str,
    name: str,
    address: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="yard name")
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM yards WHERE name = ?", (clean_name,)) is not None:
            raise ConflictError(f"yard {clean_name!r} already exists", code="yard_exists")
        cursor = conn.execute(
            "INSERT INTO yards (name, address, notes, created_at) VALUES (?, ?, ?, ?)",
            (
                clean_name,
                optional_text(address, field="address"),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        yard_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="yard.create",
            entity_type="yard",
            entity_id=yard_id,
            detail={"name": clean_name},
        )
        return _yard_row(conn, yard_id)


def get_yard(db: Database, yard_id: int) -> Row:
    with db.read() as conn:
        return _yard_row(conn, yard_id)


def list_yards(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, YARD_STATUSES, field="yard status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT y.*, COUNT(DISTINCT l.id) AS location_count,"
            " COALESCE(SUM(cl.quantity), 0) AS units_stored"
            " FROM yards y"
            " LEFT JOIN yard_locations l ON l.yard_id = y.id"
            " LEFT JOIN component_locations cl ON cl.location_id = l.id"
            " WHERE (? IS NULL OR y.status = ?) GROUP BY y.id ORDER BY y.name",
            (status, status),
        )


def set_yard_status(db: Database, *, actor: str, yard_id: int, status: str) -> Row:
    """Close or reopen a yard.

    Closing is refused while stock is stored there or a live delivery
    is booked from or to it: both would strand physical units or a
    vehicle movement with nowhere to go.
    """
    actor = require_actor(actor)
    clean_status = require_choice(status, YARD_STATUSES, field="yard status")
    with db.transaction() as conn:
        yard = _yard_row(conn, yard_id)
        if clean_status == "closed" and yard["status"] != "closed":
            if int(yard["units_stored"]) > 0:
                raise ConflictError(
                    f"yard {yard['name']!r} still stores {yard['units_stored']} unit(s)",
                    code="yard_has_stock",
                )
            live = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM deliveries"
                " WHERE (from_yard_id = ? OR to_yard_id = ?)"
                " AND status IN ('planned', 'loaded', 'in_transit')",
                (yard_id, yard_id),
            )
            if live is not None and int(live["n"]) > 0:
                raise ConflictError(
                    f"yard {yard['name']!r} still has {live['n']} live delivery(ies)",
                    code="yard_has_live_deliveries",
                )
        conn.execute("UPDATE yards SET status = ? WHERE id = ?", (clean_status, yard_id))
        db.audit(
            conn,
            actor=actor,
            action="yard.status",
            entity_type="yard",
            entity_id=yard_id,
            detail={"from": yard["status"], "to": clean_status},
        )
        return _yard_row(conn, yard_id)


def require_active_yard(conn: sqlite3.Connection, yard_id: int) -> Row:
    """Fetch a yard inside a transaction, refusing closed yards."""
    yard = fetch_one(conn, "SELECT * FROM yards WHERE id = ?", (yard_id,))
    if yard is None:
        raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
    if yard["status"] != "active":
        raise ConflictError(f"yard {yard['name']!r} is closed", code="yard_closed")
    return yard
