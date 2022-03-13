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

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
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


# -- locations ---------------------------------------------------------------


def _location_row(conn: sqlite3.Connection, location_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT l.*, y.name AS yard_name, y.status AS yard_status,"
        " COALESCE(SUM(cl.quantity), 0) AS units_stored"
        " FROM yard_locations l JOIN yards y ON y.id = l.yard_id"
        " LEFT JOIN component_locations cl ON cl.location_id = l.id"
        " WHERE l.id = ? GROUP BY l.id",
        (location_id,),
    )
    if row is None:
        raise NotFoundError(f"location {location_id} does not exist", code="location_not_found")
    capacity = int(row["capacity_units"])
    row["capacity_remaining"] = capacity - int(row["units_stored"]) if capacity else None
    return row


def create_location(
    db: Database,
    *,
    actor: str,
    yard_id: int,
    code: str,
    kind: str = "bay",
    capacity_units: int = 0,
    notes: str | None = None,
) -> Row:
    """Add a bay, rack or quarantine area to an active yard.

    ``capacity_units`` is the most units (all components, both
    condition pools) the location may hold; 0 means no stated limit.
    Codes are upper-cased and unique within the yard, so ``A1`` in the
    north yard and ``A1`` in the south yard are different places.
    """
    actor = require_actor(actor)
    clean_code = require_text(code, field="location code", max_length=32).upper()
    clean_kind = require_choice(kind, LOCATION_KINDS, field="location kind")
    require_non_negative_int(capacity_units, field="capacity")
    with db.transaction() as conn:
        yard = require_active_yard(conn, yard_id)
        duplicate = fetch_one(
            conn,
            "SELECT id FROM yard_locations WHERE yard_id = ? AND code = ?",
            (yard_id, clean_code),
        )
        if duplicate is not None:
            raise ConflictError(
                f"yard {yard['name']!r} already has a location {clean_code}",
                code="location_exists",
            )
        cursor = conn.execute(
            "INSERT INTO yard_locations (yard_id, code, kind, capacity_units, notes,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                yard_id,
                clean_code,
                clean_kind,
                capacity_units,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        location_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="location.create",
            entity_type="yard_location",
            entity_id=location_id,
            detail={"yard_id": yard_id, "code": clean_code, "kind": clean_kind},
        )
        return _location_row(conn, location_id)


def get_location(db: Database, location_id: int) -> Row:
    with db.read() as conn:
        return _location_row(conn, location_id)


def list_locations(
    db: Database, *, yard_id: int | None = None, status: str | None = None
) -> list[Row]:
    if status is not None:
        status = require_choice(status, LOCATION_STATUSES, field="location status")
    with db.read() as conn:
        if yard_id is not None:
            _yard_row(conn, yard_id)
        rows = fetch_all(
            conn,
            "SELECT l.*, y.name AS yard_name, y.status AS yard_status,"
            " COALESCE(SUM(cl.quantity), 0) AS units_stored"
            " FROM yard_locations l JOIN yards y ON y.id = l.yard_id"
            " LEFT JOIN component_locations cl ON cl.location_id = l.id"
            " WHERE (? IS NULL OR l.yard_id = ?) AND (? IS NULL OR l.status = ?)"
            " GROUP BY l.id ORDER BY y.name, l.code",
            (yard_id, yard_id, status, status),
        )
    for row in rows:
        capacity = int(row["capacity_units"])
        row["capacity_remaining"] = capacity - int(row["units_stored"]) if capacity else None
    return rows


def set_location_status(db: Database, *, actor: str, location_id: int, status: str) -> Row:
    """Block, close or reopen a location.

    A location holding stock cannot leave service: the units would
    become unfindable. Pick or move them first.
    """
    actor = require_actor(actor)
    clean_status = require_choice(status, LOCATION_STATUSES, field="location status")
    with db.transaction() as conn:
        location = _location_row(conn, location_id)
        if clean_status != "active" and int(location["units_stored"]) > 0:
            raise ConflictError(
                f"location {location['code']} still holds {location['units_stored']} unit(s)",
                code="location_has_stock",
            )
        conn.execute(
            "UPDATE yard_locations SET status = ? WHERE id = ?", (clean_status, location_id)
        )
        db.audit(
            conn,
            actor=actor,
            action="location.status",
            entity_type="yard_location",
            entity_id=location_id,
            detail={"code": location["code"], "from": location["status"], "to": clean_status},
        )
        return _location_row(conn, location_id)


def require_usable_location(conn: sqlite3.Connection, location_id: int) -> Row:
    """Fetch a location inside a transaction, refusing unusable ones.

    Stock movements need an active location in an active yard; a
    blocked bay (forklift damage, stocktake) or a closed yard refuses
    put-away, picks and moves alike.
    """
    location = _location_row(conn, location_id)
    if location["yard_status"] != "active":
        raise ConflictError(f"yard {location['yard_name']!r} is closed", code="yard_closed")
    if location["status"] != "active":
        raise ConflictError(
            f"location {location['code']} is {location['status']} and cannot take stock movements",
            code="location_not_active",
        )
    return location


def check_location_capacity(location: Row, additional_units: int) -> None:
    """Refuse a put-away or move that would overfill a location.

    Capacity counts every unit stored there, all components and both
    condition pools. A capacity of 0 means no stated limit. Filling a
    location exactly to capacity is allowed; one unit over is refused
    with the exact excess.
    """
    if additional_units < 0:
        raise ValidationError("additional units must not be negative", code="int_negative")
    capacity = int(location["capacity_units"])
    if capacity == 0:
        return
    used = int(location["units_stored"])
    if used + additional_units > capacity:
        raise ConflictError(
            f"location {location['code']} holds {used} of {capacity} unit(s); "
            f"adding {additional_units} would exceed capacity by "
            f"{used + additional_units - capacity}",
            code="location_capacity_exceeded",
        )
