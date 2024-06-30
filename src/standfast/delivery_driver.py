"""Driver assignment gate for deliveries.

Split from :mod:`standfast.deliveries` so neither module grows
past the size cap: a driver must be an active driver in an active
crew, and -- with a vehicle and date -- hold a licence the
vehicle kind requires (opt-in by record).
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError
from standfast.fleet import check_driver_licence
from standfast.store import Row, fetch_one


def check_driver(
    conn: sqlite3.Connection,
    driver_member_id: int | None,
    *,
    vehicle_id: int | None = None,
    on_date: date | None = None,
) -> Row | None:
    """Validate a driver assignment: active driver, active crew, licence.

    With a vehicle and date, the licence gate applies too (opt-in
    by record: see :func:`standfast.fleet.check_driver_licence`).
    """
    if driver_member_id is None:
        return None
    member = fetch_one(
        conn,
        "SELECT m.*, cr.name AS crew_name, cr.status AS crew_status"
        " FROM crew_members m JOIN crews cr ON cr.id = m.crew_id WHERE m.id = ?",
        (driver_member_id,),
    )
    if member is None:
        raise NotFoundError(
            f"crew member {driver_member_id} does not exist", code="crew_member_not_found"
        )
    if not int(member["active"]):
        raise ConflictError(
            f"crew member {member['name']!r} is inactive and cannot drive",
            code="driver_inactive",
        )
    if member["role"] != "driver":
        raise ConflictError(
            f"crew member {member['name']!r} is a {member['role']}, not a driver",
            code="driver_role_invalid",
        )
    if member["crew_status"] != "active":
        raise ConflictError(
            f"crew {member['crew_name']!r} is inactive and cannot take deliveries",
            code="crew_inactive",
        )
    check_driver_licence(conn, driver_member_id, vehicle_id=vehicle_id, on_date=on_date)
    return member
