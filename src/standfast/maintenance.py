"""Maintenance schedules and service records for vehicles and equipment.

A schedule says one asset -- a vehicle, or a named piece of yard
equipment such as a forklift -- needs one kind of service every so
many days and/or kilometres. Recording a service resets the next due
date and odometer reading from when it was actually done.

Safety-critical vehicle services (MOT, brake inspection, the
operator's own definition flagged on the schedule) block planning:
a vehicle may not be scheduled for a job or delivery on a date after
a safety-critical service falls due, nor at all once its odometer
has reached a safety-critical kilometre limit. Non-safety services
only appear in the due report. The boundary is deliberate: a service
due *on* a date may still be done that day, so planning that day is
allowed and the day after is not; a kilometre limit is reached, not
passed, so planning at the limit is already too late.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_positive_int,
    require_text,
)

ASSET_KINDS = ("vehicle", "equipment")
SCHEDULE_STATUSES = ("active", "inactive")


def schedule_row(conn: sqlite3.Connection, schedule_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT ms.*, v.registration AS vehicle_registration,"
        " v.odometer_km AS vehicle_odometer_km, y.name AS yard_name"
        " FROM maintenance_schedules ms"
        " LEFT JOIN vehicles v ON v.id = ms.vehicle_id"
        " LEFT JOIN yards y ON y.id = ms.yard_id WHERE ms.id = ?",
        (schedule_id,),
    )
    if row is None:
        raise NotFoundError(
            f"maintenance schedule {schedule_id} does not exist",
            code="maintenance_schedule_not_found",
        )
    row["safety_critical"] = bool(row["safety_critical"])
    return row


def create_maintenance_schedule(
    db: Database,
    *,
    actor: str,
    service_kind: str,
    vehicle_id: int | None = None,
    equipment_name: str | None = None,
    yard_id: int | None = None,
    safety_critical: bool = False,
    interval_days: int | None = None,
    interval_km: int | None = None,
    last_done_on: date | None = None,
    last_done_km: int | None = None,
    next_due_on: date | None = None,
    next_due_km: int | None = None,
    notes: str | None = None,
) -> Row:
    """Create a service schedule for a vehicle or a piece of equipment.

    Next-due values default from last-done plus the interval; with
    neither given, the clock starts today (or at the vehicle's
    current odometer). One active schedule per asset and service
    kind: a second MOT schedule for the same truck is a data error,
    not a second MOT.
    """
    actor = require_actor(actor)
    clean_kind = require_text(service_kind, field="service kind", max_length=100).lower()
    if (vehicle_id is None) == (equipment_name is None):
        raise ValidationError(
            "a schedule needs exactly one of --vehicle-id or --equipment",
            code="maintenance_asset_required",
        )
    clean_equipment = (
        require_text(equipment_name, field="equipment name") if equipment_name else None
    )
    if interval_days is None and interval_km is None:
        raise ValidationError(
            "a schedule needs an interval in days, kilometres, or both",
            code="maintenance_interval_required",
        )
    if interval_days is not None:
        require_positive_int(interval_days, field="interval days")
    if interval_km is not None:
        require_positive_int(interval_km, field="interval km")
        if vehicle_id is None:
            raise ValidationError(
                "equipment schedules are date-based; kilometre intervals need a vehicle",
                code="maintenance_km_needs_vehicle",
            )
    if last_done_km is not None:
        require_non_negative_int(last_done_km, field="last done km")
    if next_due_km is not None:
        require_non_negative_int(next_due_km, field="next due km")
    if interval_days is None and (last_done_on is not None or next_due_on is not None):
        raise ValidationError("due dates need a day interval", code="maintenance_interval_mismatch")
    if interval_km is None and (last_done_km is not None or next_due_km is not None):
        raise ValidationError(
            "due odometer readings need a kilometre interval",
            code="maintenance_interval_mismatch",
        )
    with db.transaction() as conn:
        vehicle = None
        if vehicle_id is not None:
            vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
            if vehicle is None:
                raise NotFoundError(
                    f"vehicle {vehicle_id} does not exist", code="vehicle_not_found"
                )
            if vehicle["status"] == "retired":
                raise ConflictError(
                    f"vehicle {vehicle['registration']} is retired and takes no schedules",
                    code="vehicle_retired",
                )
        if yard_id is not None:
            yard = fetch_one(conn, "SELECT id FROM yards WHERE id = ?", (yard_id,))
            if yard is None:
                raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
        duplicate = fetch_one(
            conn,
            "SELECT id FROM maintenance_schedules WHERE status = 'active'"
            " AND service_kind = ?"
            " AND ((? IS NOT NULL AND vehicle_id = ?)"
            "      OR (? IS NOT NULL AND equipment_name = ?))",
            (clean_kind, vehicle_id, vehicle_id, clean_equipment, clean_equipment),
        )
        if duplicate is not None:
            raise ConflictError(
                f"an active {clean_kind!r} schedule already exists for this asset",
                code="maintenance_schedule_exists",
            )
        if interval_days is not None and next_due_on is None:
            base = last_done_on or date.today()
            next_due_on = base + timedelta(days=interval_days)
        if interval_km is not None and next_due_km is None:
            assert vehicle is not None
            base_km = last_done_km if last_done_km is not None else int(vehicle["odometer_km"])
            next_due_km = base_km + interval_km
        cursor = conn.execute(
            "INSERT INTO maintenance_schedules (asset_kind, vehicle_id, equipment_name,"
            " yard_id, service_kind, safety_critical, interval_days, interval_km,"
            " last_done_on, last_done_km, next_due_on, next_due_km, notes, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "vehicle" if vehicle_id is not None else "equipment",
                vehicle_id,
                clean_equipment,
                yard_id,
                clean_kind,
                int(safety_critical),
                interval_days,
                interval_km,
                last_done_on.isoformat() if last_done_on else None,
                last_done_km,
                next_due_on.isoformat() if next_due_on else None,
                next_due_km,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        schedule_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="maintenance_schedule.create",
            entity_type="maintenance_schedule",
            entity_id=schedule_id,
            detail={
                "service_kind": clean_kind,
                "vehicle_id": vehicle_id,
                "equipment_name": clean_equipment,
                "safety_critical": safety_critical,
                "next_due_on": next_due_on.isoformat() if next_due_on else None,
                "next_due_km": next_due_km,
            },
        )
        return schedule_row(conn, schedule_id)


def get_maintenance_schedule(db: Database, schedule_id: int) -> Row:
    with db.read() as conn:
        row = schedule_row(conn, schedule_id)
        row["service_records"] = fetch_all(
            conn,
            "SELECT * FROM service_records WHERE schedule_id = ?"
            " ORDER BY serviced_on DESC, id DESC",
            (schedule_id,),
        )
        return row


def list_maintenance_schedules(
    db: Database,
    *,
    status: str | None = None,
    vehicle_id: int | None = None,
    safety_critical: bool | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, SCHEDULE_STATUSES, field="schedule status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ms.*, v.registration AS vehicle_registration,"
            " v.odometer_km AS vehicle_odometer_km, y.name AS yard_name"
            " FROM maintenance_schedules ms"
            " LEFT JOIN vehicles v ON v.id = ms.vehicle_id"
            " LEFT JOIN yards y ON y.id = ms.yard_id"
            " WHERE (? IS NULL OR ms.status = ?)"
            " AND (? IS NULL OR ms.vehicle_id = ?)"
            " AND (? IS NULL OR ms.safety_critical = ?)"
            " ORDER BY ms.next_due_on IS NULL, ms.next_due_on, ms.id",
            (
                status,
                status,
                vehicle_id,
                vehicle_id,
                int(safety_critical) if safety_critical is not None else None,
                int(safety_critical) if safety_critical is not None else None,
            ),
        )
    for row in rows:
        row["safety_critical"] = bool(row["safety_critical"])
    return rows


def set_maintenance_schedule_status(
    db: Database, *, actor: str, schedule_id: int, status: str
) -> Row:
    actor = require_actor(actor)
    clean_status = require_choice(status, SCHEDULE_STATUSES, field="schedule status")
    with db.transaction() as conn:
        schedule = schedule_row(conn, schedule_id)
        if clean_status == "active" and schedule["status"] != "active":
            duplicate = fetch_one(
                conn,
                "SELECT id FROM maintenance_schedules WHERE status = 'active' AND id != ?"
                " AND service_kind = ?"
                " AND ((vehicle_id IS NOT NULL AND vehicle_id = ?)"
                "      OR (equipment_name IS NOT NULL AND equipment_name = ?))",
                (
                    schedule_id,
                    schedule["service_kind"],
                    schedule["vehicle_id"],
                    schedule["equipment_name"],
                ),
            )
            if duplicate is not None:
                raise ConflictError(
                    f"an active {schedule['service_kind']!r} schedule already exists "
                    "for this asset",
                    code="maintenance_schedule_exists",
                )
        conn.execute(
            "UPDATE maintenance_schedules SET status = ? WHERE id = ?",
            (clean_status, schedule_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="maintenance_schedule.status",
            entity_type="maintenance_schedule",
            entity_id=schedule_id,
            detail={"from": schedule["status"], "to": clean_status},
        )
        return schedule_row(conn, schedule_id)
