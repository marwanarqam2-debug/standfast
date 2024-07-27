"""Fleet depth: vehicle inspections, defects, driver licences.

An inspection is a dated checklist session; its defects carry a
severity. Open critical defects take the vehicle out of service
(derived, never stored) and :func:`check_vehicle_in_service`
refuses scheduling until they are rectified -- the same gate jobs,
deliveries and the planner already share for maintenance. Major
defects warn through reports but do not block; minor defects are
recorded for the next service.

Licences are opt-in enforcement, like certification requirements:
once a member has any licence on record, driving needs the
category the vehicle kind requires, valid on the day. A member
with no licence record is grandfathered (and listed in the
licence report), so recording the first licence never silently
grounds the existing fleet.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_non_negative_int,
    require_text,
    require_upper_choice,
)

SEVERITIES = ("minor", "major", "critical")
DEFECT_STATUSES = ("open", "rectified")
INSPECTION_RESULTS = ("pass", "fail")
LICENCE_CATEGORIES = ("B", "BE", "C1", "C", "CE", "D1", "D")
LICENCE_STATUSES = ("active", "revoked")

# Vehicle kind -> licence categories that may drive it. A higher
# category covers the lower ones it legally includes; stated here
# once so the gate and the report can never disagree.
REQUIRED_CATEGORIES: dict[str, tuple[str, ...]] = {
    "pickup": ("B", "BE", "C1", "C", "CE", "D1", "D"),
    "van": ("B", "BE", "C1", "C", "CE", "D1", "D"),
    "flatbed": ("C1", "C", "CE"),
    "truck": ("C", "CE"),
    "other": ("B", "BE", "C1", "C", "CE", "D1", "D"),
}


def _vehicle_row(conn: sqlite3.Connection, vehicle_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM vehicles WHERE id = ?",
        (vehicle_id,),
        f"vehicle {vehicle_id} does not exist",
        code="vehicle_not_found",
    )


def open_defects(conn: sqlite3.Connection, vehicle_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM vehicle_defects WHERE vehicle_id = ? AND status = 'open'"
        " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'major' THEN 1"
        " ELSE 2 END, id",
        (vehicle_id,),
    )


def vehicle_out_of_service(conn: sqlite3.Connection, vehicle_id: int) -> list[Row]:
    """Open critical defects; non-empty means out of service."""
    return fetch_all(
        conn,
        "SELECT * FROM vehicle_defects WHERE vehicle_id = ?"
        " AND status = 'open' AND severity = 'critical' ORDER BY id",
        (vehicle_id,),
    )


def check_vehicle_in_service(conn: sqlite3.Connection, vehicle_id: int) -> None:
    """Refuse a vehicle with open critical defects, naming them."""
    defects = vehicle_out_of_service(conn, vehicle_id)
    if defects:
        vehicle = _vehicle_row(conn, vehicle_id)
        items = "; ".join(f"{d['item']}: {d['description']}" for d in defects)
        raise ConflictError(
            f"vehicle {vehicle['registration']} is out of service with"
            f" {len(defects)} open critical defect(s): {items}",
            code="vehicle_out_of_service",
        )


def check_driver_licence(
    conn: sqlite3.Connection,
    driver_member_id: int,
    *,
    vehicle_id: int | None,
    on_date: date | None,
) -> None:
    """Licence gate for one driver/vehicle/date, opt-in by record.

    No licence rows for the member means grandfathered.
    Otherwise the member needs an active licence in a category the vehicle kind
    requires, issued on or before and expiring on or after the day.
    """
    if vehicle_id is None or on_date is None:
        return
    licences = fetch_all(
        conn,
        "SELECT * FROM driver_licences WHERE member_id = ? ORDER BY category",
        (driver_member_id,),
    )
    if not licences:
        return
    vehicle = _vehicle_row(conn, vehicle_id)
    required = REQUIRED_CATEGORIES.get(str(vehicle["kind"]), LICENCE_CATEGORIES)
    member = fetch_one(conn, "SELECT name FROM crew_members WHERE id = ?", (driver_member_id,))
    name = str(member["name"]) if member else str(driver_member_id)
    for licence in licences:
        if (
            licence["status"] == "active"
            and licence["category"] in required
            and str(licence["issued_on"]) <= on_date.isoformat() <= str(licence["expires_on"])
        ):
            return
    held = ", ".join(
        f"{licence['category']} ({licence['status']}, expires {licence['expires_on']})"
        for licence in licences
    )
    raise ConflictError(
        f"driver {name} may not drive {vehicle['registration']}"
        f" ({vehicle['kind']}) on {on_date.isoformat()}: needs category"
        f" {'/'.join(required)}, holds {held}",
        code="driver_licence_invalid",
    )


def _inspection_row(conn: sqlite3.Connection, inspection_id: int) -> Row:
    row = require_row(
        conn,
        "SELECT i.*, v.registration, v.kind AS vehicle_kind"
        " FROM vehicle_inspections i JOIN vehicles v ON v.id = i.vehicle_id"
        " WHERE i.id = ?",
        (inspection_id,),
        f"vehicle inspection {inspection_id} does not exist",
        code="vehicle_inspection_not_found",
    )
    row["defects"] = fetch_all(
        conn,
        "SELECT * FROM vehicle_defects WHERE inspection_id = ? ORDER BY id",
        (inspection_id,),
    )
    return row


def record_inspection(
    db: Database,
    *,
    actor: str,
    vehicle_id: int,
    inspector: str,
    defects: list[tuple[str, str, str]] | None = None,
    inspected_on: date | None = None,
    odometer_km: int | None = None,
    notes: str | None = None,
) -> Row:
    """Record one inspection with its defects, atomically.

    ``defects`` is a list of ``(item, severity, description)``. The
    result is derived: any major or critical defect fails the
    inspection; minor-only or clean passes. The result is stored
    so the certificate of the day never changes under later edits.
    """
    actor = require_actor(actor)
    clean_inspector = require_text(inspector, field="inspector", max_length=100)
    if odometer_km is not None:
        require_non_negative_int(odometer_km, field="odometer")
    clean_defects: list[tuple[str, str, str]] = []
    for item, severity, description in defects or []:
        clean_defects.append(
            (
                require_text(item, field="defect item", max_length=100),
                require_choice(severity, SEVERITIES, field="severity"),
                require_text(description, field="defect description", max_length=500),
            )
        )
    result = (
        "fail"
        if any(severity in ("major", "critical") for _, severity, _ in clean_defects)
        else "pass"
    )
    effective = inspected_on or date.today()
    with db.transaction() as conn:
        vehicle = _vehicle_row(conn, vehicle_id)
        cursor = conn.execute(
            "INSERT INTO vehicle_inspections (reference, vehicle_id, inspected_on,"
            " inspector, odometer_km, result, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                vehicle_id,
                effective.isoformat(),
                clean_inspector,
                odometer_km,
                result,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        inspection_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "vehicle_inspections", inspection_id, "VINSP")
        for item, severity, description in clean_defects:
            conn.execute(
                "INSERT INTO vehicle_defects (inspection_id, vehicle_id, item,"
                " severity, description, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (inspection_id, vehicle_id, item, severity, description, actor, db.now_iso()),
            )
        if odometer_km is not None and odometer_km > int(vehicle["odometer_km"] or 0):
            conn.execute(
                "UPDATE vehicles SET odometer_km = ? WHERE id = ?",
                (odometer_km, vehicle_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="vehicle_inspection.record",
            entity_type="vehicle_inspection",
            entity_id=inspection_id,
            detail={
                "reference": reference,
                "registration": vehicle["registration"],
                "result": result,
                "defects": len(clean_defects),
                "critical": sum(1 for _, s, _ in clean_defects if s == "critical"),
            },
        )
        row = _inspection_row(conn, inspection_id)
    return row


def get_inspection(db: Database, inspection_id: int) -> Row:
    with db.read() as conn:
        return _inspection_row(conn, inspection_id)


def list_inspections(
    db: Database, *, vehicle_id: int | None = None, result: str | None = None
) -> list[Row]:
    rows = filtered_rows(
        db,
        "SELECT i.*, v.registration, v.kind AS vehicle_kind"
        " FROM vehicle_inspections i JOIN vehicles v ON v.id = i.vehicle_id",
        filters={
            "i.vehicle_id = ?": vehicle_id,
            "i.result = ?": choice_or_none(result, INSPECTION_RESULTS, field="result"),
        },
        suffix=" ORDER BY i.inspected_on DESC, i.id DESC",
    )
    with db.read() as conn:
        for row in rows:
            row["defects"] = fetch_all(
                conn,
                "SELECT * FROM vehicle_defects WHERE inspection_id = ? ORDER BY id",
                (row["id"],),
            )
    return rows


def _defect_row(conn: sqlite3.Connection, defect_id: int) -> Row:
    return require_row(
        conn,
        "SELECT d.*, v.registration FROM vehicle_defects d"
        " JOIN vehicles v ON v.id = d.vehicle_id WHERE d.id = ?",
        (defect_id,),
        f"vehicle defect {defect_id} does not exist",
        code="vehicle_defect_not_found",
    )


def list_defects(
    db: Database,
    *,
    vehicle_id: int | None = None,
    status: str | None = None,
    severity: str | None = None,
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT d.*, v.registration FROM vehicle_defects d JOIN vehicles v ON v.id = d.vehicle_id",
        filters={
            "d.vehicle_id = ?": vehicle_id,
            "d.status = ?": choice_or_none(status, DEFECT_STATUSES, field="status"),
            "d.severity = ?": choice_or_none(severity, SEVERITIES, field="severity"),
        },
        suffix=" ORDER BY d.id DESC",
    )


def link_defect_maintenance(
    db: Database, *, actor: str, defect_id: int, maintenance_schedule_id: int
) -> Row:
    """Link an open defect to the maintenance schedule that fixes it."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        defect = _defect_row(conn, defect_id)
        if defect["status"] != "open":
            raise StateError(f"defect {defect_id} is already rectified", code="defect_rectified")
        schedule = require_row(
            conn,
            "SELECT * FROM maintenance_schedules WHERE id = ?",
            (maintenance_schedule_id,),
            f"maintenance schedule {maintenance_schedule_id} does not exist",
            code="maintenance_schedule_not_found",
        )
        if schedule["vehicle_id"] is not None and int(schedule["vehicle_id"]) != int(
            defect["vehicle_id"]
        ):
            raise ValidationError(
                "maintenance schedule belongs to a different vehicle",
                code="maintenance_vehicle_mismatch",
            )
        conn.execute(
            "UPDATE vehicle_defects SET maintenance_schedule_id = ? WHERE id = ?",
            (maintenance_schedule_id, defect_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="vehicle_defect.link_maintenance",
            entity_type="vehicle_defect",
            entity_id=defect_id,
            detail={"maintenance_schedule_id": maintenance_schedule_id},
        )
        row = _defect_row(conn, defect_id)
    return row


def rectify_defect(
    db: Database,
    *,
    actor: str,
    defect_id: int,
    rectified_by: str,
    rectified_on: date | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_by = require_text(rectified_by, field="rectified by", max_length=100)
    effective = rectified_on or date.today()
    with db.transaction() as conn:
        defect = _defect_row(conn, defect_id)
        if defect["status"] != "open":
            raise StateError(f"defect {defect_id} is already rectified", code="defect_rectified")
        conn.execute(
            "UPDATE vehicle_defects SET status = 'rectified', rectified_on = ?,"
            " rectified_by = ?, rectification_notes = ? WHERE id = ?",
            (effective.isoformat(), clean_by, optional_text(notes, field="notes"), defect_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="vehicle_defect.rectify",
            entity_type="vehicle_defect",
            entity_id=defect_id,
            detail={"registration": defect["registration"], "item": defect["item"]},
        )
        row = _defect_row(conn, defect_id)
    return row


def _licence_row(conn: sqlite3.Connection, licence_id: int) -> Row:
    return require_row(
        conn,
        "SELECT l.*, m.name AS member_name FROM driver_licences l"
        " JOIN crew_members m ON m.id = l.member_id WHERE l.id = ?",
        (licence_id,),
        f"driver licence {licence_id} does not exist",
        code="driver_licence_not_found",
    )


def record_licence(
    db: Database,
    *,
    actor: str,
    member_id: int,
    category: str,
    licence_number: str,
    issued_on: date,
    expires_on: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_category = require_upper_choice(category, LICENCE_CATEGORIES, field="licence category")
    clean_number = require_text(licence_number, field="licence number", max_length=64)
    require_date_range(issued_on, expires_on, start_field="issued on", end_field="expires on")
    with db.transaction() as conn:
        member = fetch_one(conn, "SELECT * FROM crew_members WHERE id = ?", (member_id,))
        if member is None:
            raise NotFoundError(
                f"crew member {member_id} does not exist", code="crew_member_not_found"
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM driver_licences WHERE member_id = ? AND category = ?"
            " AND status = 'active'",
            (member_id, clean_category),
        )
        if existing is not None:
            raise ConflictError(
                f"{member['name']} already holds an active category"
                f" {clean_category} licence; revoke it before recording a renewal",
                code="licence_exists",
            )
        cursor = conn.execute(
            "INSERT INTO driver_licences (member_id, category, licence_number,"
            " issued_on, expires_on, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                clean_category,
                clean_number,
                issued_on.isoformat(),
                expires_on.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        licence_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="driver_licence.record",
            entity_type="driver_licence",
            entity_id=licence_id,
            detail={"member_id": member_id, "category": clean_category},
        )
        row = _licence_row(conn, licence_id)
    return row


def list_licences(
    db: Database, *, member_id: int | None = None, status: str | None = None
) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT l.*, m.name AS member_name FROM driver_licences l"
        " JOIN crew_members m ON m.id = l.member_id",
        filters={
            "l.member_id = ?": member_id,
            "l.status = ?": choice_or_none(status, LICENCE_STATUSES, field="status"),
        },
        suffix=" ORDER BY m.name, l.category",
    )


def revoke_licence(db: Database, *, actor: str, licence_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason", max_length=500)
    with db.transaction() as conn:
        licence = _licence_row(conn, licence_id)
        if licence["status"] != "active":
            raise StateError(f"licence {licence_id} is already revoked", code="licence_revoked")
        conn.execute(
            "UPDATE driver_licences SET status = 'revoked', revoked_by = ?,"
            " revoked_at = ?, revoke_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, licence_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="driver_licence.revoke",
            entity_type="driver_licence",
            entity_id=licence_id,
            detail={"member_id": licence["member_id"], "category": licence["category"]},
        )
        row = _licence_row(conn, licence_id)
    return row
