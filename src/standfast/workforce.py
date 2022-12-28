"""Crews and vehicles: who goes out, and in what.

A crew is a named team with members and roles; a vehicle is a registered
truck, flatbed or van with a payload (kg) and load volume (litres) that
transport load planning checks against. Both have a status, and neither
can be taken out of service while live jobs or deliveries are booked
against it -- the diary in :mod:`standfast.jobs` and the delivery plan in
:mod:`standfast.deliveries` depend on them being there.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_text,
)

CREW_ROLES = ("supervisor", "advanced", "scaffolder", "labourer", "driver")
CREW_STATUSES = ("active", "inactive")
VEHICLE_KINDS = ("truck", "flatbed", "van", "pickup", "other")
VEHICLE_STATUSES = ("active", "maintenance", "retired")


def _refuse_live_work(
    conn: sqlite3.Connection,
    *,
    label: str,
    entity_id: int,
    checks: tuple[tuple[str, str, str], ...],
) -> None:
    """Refuse taking a crew/vehicle out of service with live promises.

    Each check is (count SQL with one ? parameter, error code, noun);
    the first non-zero count refuses, naming the work. One home for
    the rule crews and vehicles share: the diary and the delivery
    plan depend on both being there.
    """
    for sql, code, noun in checks:
        row = fetch_one(conn, sql, (entity_id,))
        if row is not None and int(row["n"]) > 0:
            raise ConflictError(f"{label} still has {row['n']} live {noun}", code=code)


# -- crews -------------------------------------------------------------------


def create_crew(
    db: Database,
    *,
    actor: str,
    name: str,
    members: Sequence[tuple[str, str]] = (),
    notes: str | None = None,
) -> Row:
    """Create a crew, optionally with its members as ``(name, role)`` pairs."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="crew name")
    clean_members = [
        (require_text(member, field="member name"), require_choice(role, CREW_ROLES, field="role"))
        for member, role in members
    ]
    if len({member for member, _ in clean_members}) != len(clean_members):
        raise ValidationError("crew members must not repeat a name", code="crew_member_duplicate")
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM crews WHERE name = ?", (clean_name,)) is not None:
            raise ConflictError(f"crew {clean_name!r} already exists", code="crew_exists")
        cursor = conn.execute(
            "INSERT INTO crews (name, notes, created_at) VALUES (?, ?, ?)",
            (clean_name, optional_text(notes, field="notes"), db.now_iso()),
        )
        crew_id = int(cursor.lastrowid or 0)
        for member, role in clean_members:
            conn.execute(
                "INSERT INTO crew_members (crew_id, name, role, created_at) VALUES (?, ?, ?, ?)",
                (crew_id, member, role, db.now_iso()),
            )
        db.audit(
            conn,
            actor=actor,
            action="crew.create",
            entity_type="crew",
            entity_id=crew_id,
            detail={"name": clean_name, "members": [m for m, _ in clean_members]},
        )
        return _crew_row(conn, crew_id)


def _crew_row(conn: sqlite3.Connection, crew_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM crews WHERE id = ?", (crew_id,))
    if row is None:
        raise NotFoundError(f"crew {crew_id} does not exist", code="crew_not_found")
    row["members"] = fetch_all(
        conn,
        "SELECT id, name, role, phone, active, hourly_rate_cents,"
        " overtime_multiplier_bp FROM crew_members WHERE crew_id = ? ORDER BY name",
        (crew_id,),
    )
    row["member_count"] = len(row["members"])
    return row


def _require_rate(hourly_rate_cents: int, overtime_multiplier_bp: int) -> None:
    require_non_negative_int(hourly_rate_cents, field="hourly rate")
    if not 10_000 <= overtime_multiplier_bp <= 40_000:
        raise ValidationError(
            "overtime multiplier must be between 10000 (1.0x) and 40000 (4.0x)"
            f" basis points, not {overtime_multiplier_bp}",
            code="overtime_multiplier_invalid",
        )


def add_crew_member(
    db: Database,
    *,
    actor: str,
    crew_id: int,
    name: str,
    role: str = "scaffolder",
    phone: str | None = None,
    hourly_rate_cents: int = 0,
    overtime_multiplier_bp: int = 15_000,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="member name")
    clean_role = require_choice(role, CREW_ROLES, field="role")
    _require_rate(hourly_rate_cents, overtime_multiplier_bp)
    with db.transaction() as conn:
        _crew_row(conn, crew_id)
        duplicate = fetch_one(
            conn,
            "SELECT id FROM crew_members WHERE crew_id = ? AND name = ?",
            (crew_id, clean_name),
        )
        if duplicate is not None:
            raise ConflictError(
                f"{clean_name!r} is already a member of crew {crew_id}",
                code="crew_member_duplicate",
            )
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, role, phone, hourly_rate_cents,"
            " overtime_multiplier_bp, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                crew_id,
                clean_name,
                clean_role,
                optional_text(phone, field="phone", max_length=50),
                hourly_rate_cents,
                overtime_multiplier_bp,
                db.now_iso(),
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="crew.member_add",
            entity_type="crew",
            entity_id=crew_id,
            detail={
                "member": clean_name,
                "role": clean_role,
                "hourly_rate_cents": hourly_rate_cents,
                "overtime_multiplier_bp": overtime_multiplier_bp,
            },
        )
        return _crew_row(conn, crew_id)


def member_row(conn: sqlite3.Connection, member_id: int) -> Row:
    """One crew member with crew name, or a typed not-found."""
    row = fetch_one(
        conn,
        "SELECT m.*, c.name AS crew_name FROM crew_members m"
        " JOIN crews c ON c.id = m.crew_id WHERE m.id = ?",
        (member_id,),
    )
    if row is None:
        raise NotFoundError(f"crew member {member_id} does not exist", code="member_not_found")
    return row


def get_member(db: Database, member_id: int) -> Row:
    with db.read() as conn:
        return member_row(conn, member_id)


def list_members(db: Database, *, crew_id: int | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT m.*, c.name AS crew_name FROM crew_members m"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE (? IS NULL OR m.crew_id = ?) ORDER BY c.name, m.name",
            (crew_id, crew_id),
        )


def set_member_rate(
    db: Database,
    *,
    actor: str,
    member_id: int,
    hourly_rate_cents: int,
    overtime_multiplier_bp: int | None = None,
) -> Row:
    """Set a member's pay rate. Existing timesheet entries keep the
    rate they were costed at; only new entries see the new rate."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        multiplier = (
            int(member["overtime_multiplier_bp"])
            if overtime_multiplier_bp is None
            else overtime_multiplier_bp
        )
        _require_rate(hourly_rate_cents, multiplier)
        conn.execute(
            "UPDATE crew_members SET hourly_rate_cents = ?,"
            " overtime_multiplier_bp = ? WHERE id = ?",
            (hourly_rate_cents, multiplier, member_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="crew.member_rate",
            entity_type="crew_member",
            entity_id=member_id,
            detail={
                "member": member["name"],
                "from_cents": member["hourly_rate_cents"],
                "to_cents": hourly_rate_cents,
                "overtime_multiplier_bp": multiplier,
            },
        )
        return member_row(conn, member_id)


def set_crew_status(db: Database, *, actor: str, crew_id: int, status: str) -> Row:
    actor = require_actor(actor)
    clean_status = require_choice(status, CREW_STATUSES, field="crew status")
    with db.transaction() as conn:
        crew = _crew_row(conn, crew_id)
        if clean_status == "inactive":
            _refuse_live_work(
                conn,
                label=f"crew {crew['name']!r}",
                entity_id=crew_id,
                checks=(
                    (
                        "SELECT COUNT(*) AS n FROM jobs WHERE crew_id = ?"
                        " AND status IN ('scheduled', 'in_progress')",
                        "crew_has_live_jobs",
                        "job(s)",
                    ),
                    (
                        "SELECT COUNT(*) AS n FROM deliveries d"
                        " JOIN crew_members m ON m.id = d.driver_member_id"
                        " WHERE m.crew_id = ?"
                        " AND d.status IN ('planned', 'loaded', 'in_transit')",
                        "crew_has_live_deliveries",
                        "delivery(ies) with a driver from this crew",
                    ),
                ),
            )
        conn.execute("UPDATE crews SET status = ? WHERE id = ?", (clean_status, crew_id))
        db.audit(
            conn,
            actor=actor,
            action="crew.status",
            entity_type="crew",
            entity_id=crew_id,
            detail={"from": crew["status"], "to": clean_status},
        )
        return _crew_row(conn, crew_id)


def list_crews(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, CREW_STATUSES, field="crew status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.*, COUNT(m.id) AS member_count FROM crews c"
            " LEFT JOIN crew_members m ON m.crew_id = c.id AND m.active = 1"
            " WHERE (? IS NULL OR c.status = ?) GROUP BY c.id ORDER BY c.name",
            (status, status),
        )
    return rows


# -- vehicles ----------------------------------------------------------------


def create_vehicle(
    db: Database,
    *,
    actor: str,
    registration: str,
    kind: str = "truck",
    capacity_kg: int = 0,
    payload_kg: int | None = None,
    volume_litres: int = 0,
    notes: str | None = None,
) -> Row:
    """Register a vehicle.

    ``payload_kg`` is the legal load limit transport planning checks;
    ``capacity_kg`` is its pre-transport name, kept in sync so older
    records and reports agree. Giving both with different values is
    refused rather than guessed at; giving one sets both. Zero means
    "not recorded", and load planning refuses to verify such a vehicle.
    """
    actor = require_actor(actor)
    clean_reg = require_text(registration, field="registration", max_length=32).upper()
    clean_kind = require_choice(kind, VEHICLE_KINDS, field="vehicle kind")
    require_non_negative_int(capacity_kg, field="capacity")
    require_non_negative_int(volume_litres, field="volume")
    if payload_kg is not None:
        require_non_negative_int(payload_kg, field="payload")
        if capacity_kg and payload_kg != capacity_kg:
            raise ValidationError(
                f"payload {payload_kg} kg disagrees with capacity {capacity_kg} kg",
                code="vehicle_capacity_mismatch",
            )
        capacity_kg = payload_kg
    else:
        payload_kg = capacity_kg
    with db.transaction() as conn:
        if (
            fetch_one(conn, "SELECT id FROM vehicles WHERE registration = ?", (clean_reg,))
            is not None
        ):
            raise ConflictError(f"vehicle {clean_reg} already exists", code="vehicle_exists")
        cursor = conn.execute(
            "INSERT INTO vehicles (registration, kind, capacity_kg, payload_kg,"
            " volume_litres, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                clean_reg,
                clean_kind,
                capacity_kg,
                payload_kg,
                volume_litres,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        vehicle_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="vehicle.create",
            entity_type="vehicle",
            entity_id=vehicle_id,
            detail={
                "registration": clean_reg,
                "kind": clean_kind,
                "payload_kg": payload_kg,
                "volume_litres": volume_litres,
            },
        )
        row = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
    assert row is not None
    return row


def set_vehicle_status(db: Database, *, actor: str, vehicle_id: int, status: str) -> Row:
    actor = require_actor(actor)
    clean_status = require_choice(status, VEHICLE_STATUSES, field="vehicle status")
    with db.transaction() as conn:
        vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
        if vehicle is None:
            raise NotFoundError(f"vehicle {vehicle_id} does not exist", code="vehicle_not_found")
        if clean_status != "active":
            _refuse_live_work(
                conn,
                label=f"vehicle {vehicle['registration']}",
                entity_id=vehicle_id,
                checks=(
                    (
                        "SELECT COUNT(*) AS n FROM jobs WHERE vehicle_id = ?"
                        " AND status IN ('scheduled', 'in_progress')",
                        "vehicle_has_live_jobs",
                        "job(s)",
                    ),
                    (
                        "SELECT COUNT(*) AS n FROM deliveries WHERE vehicle_id = ?"
                        " AND status IN ('planned', 'loaded', 'in_transit')",
                        "vehicle_has_live_deliveries",
                        "delivery(ies)",
                    ),
                ),
            )
        conn.execute("UPDATE vehicles SET status = ? WHERE id = ?", (clean_status, vehicle_id))
        db.audit(
            conn,
            actor=actor,
            action="vehicle.status",
            entity_type="vehicle",
            entity_id=vehicle_id,
            detail={"from": vehicle["status"], "to": clean_status},
        )
        updated = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
    assert updated is not None
    return updated


def list_vehicles(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, VEHICLE_STATUSES, field="vehicle status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM vehicles WHERE (? IS NULL OR status = ?) ORDER BY registration",
            (status, status),
        )
