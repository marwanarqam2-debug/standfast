"""Diary checks: crew/vehicle availability and overlap refusal.

Split from :mod:`standfast.jobs` at the check seam: these functions
answer "may this crew and vehicle be promised then?" inside the
caller's transaction, and are shared by job scheduling and delivery
planning. ``standfast.jobs`` re-exports them for existing callers.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError
from standfast.fleet import check_vehicle_in_service
from standfast.leave import crew_unavailability
from standfast.store import fetch_all, fetch_one


def check_crew_vehicle(
    conn: sqlite3.Connection,
    crew_id: int | None,
    vehicle_id: int | None,
    scheduled_date: date | None = None,
    job_kind: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> None:
    """Crew and vehicle exist, are in service, and may legally go out.

    With ``scheduled_date`` given, a vehicle past a safety-critical
    maintenance due date is refused for that date (see
    :func:`standfast.maintenance.check_vehicle_maintenance`), and a
    a vehicle with open critical defects is out of service, and a
    crew with a member on approved leave (or under an availability
    exception overlapping the window, when times are given) is
    refused naming every unavailable member. With ``job_kind`` and a
    date, the crew must also be certification-eligible for that kind
    on that date.
    """
    if crew_id is not None:
        crew = fetch_one(conn, "SELECT * FROM crews WHERE id = ?", (crew_id,))
        if crew is None:
            raise NotFoundError(f"crew {crew_id} does not exist", code="crew_not_found")
        if crew["status"] != "active":
            raise ConflictError(
                f"crew {crew['name']!r} is inactive and cannot take jobs",
                code="crew_inactive",
            )
        if scheduled_date is not None:
            away = crew_unavailability(conn, crew_id, scheduled_date, start_time, end_time)
            if away:
                names = "; ".join(f"{row['member_name']} {row['reason']}" for row in away)
                raise ConflictError(
                    f"crew {crew['name']!r} cannot be scheduled"
                    f" {scheduled_date.isoformat()}: {names}",
                    code="crew_member_unavailable",
                )
        if job_kind is not None and scheduled_date is not None:
            from standfast.eligibility import check_crew_eligibility

            check_crew_eligibility(conn, crew_id, job_kind, scheduled_date)
    if vehicle_id is not None:
        vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
        if vehicle is None:
            raise NotFoundError(f"vehicle {vehicle_id} does not exist", code="vehicle_not_found")
        if vehicle["status"] != "active":
            raise ConflictError(
                f"vehicle {vehicle['registration']} is {vehicle['status']} and cannot take jobs",
                code="vehicle_not_active",
            )
        check_vehicle_in_service(conn, vehicle_id)
        if scheduled_date is not None:
            from standfast.maintenance import check_vehicle_maintenance

            check_vehicle_maintenance(conn, vehicle_id, scheduled_date)


def check_diary_conflicts(
    conn: sqlite3.Connection,
    *,
    scheduled_date: date,
    start_time: str,
    end_time: str,
    crew_id: int | None,
    vehicle_id: int | None,
    exclude_job_id: int | None = None,
) -> None:
    """Refuse diary overlaps for the same crew or vehicle on the same date.

    Two jobs overlap when each starts before the other ends; a job ending
    at 12:00 and another starting at 12:00 do not overlap. Cancelled and
    completed jobs free their slot. Delivery planning reuses this check
    so a vehicle or a driver's crew cannot be promised to a delivery and
    a job at the same time.
    """
    if crew_id is None and vehicle_id is None:
        return
    clashes = fetch_all(
        conn,
        "SELECT id, reference, start_time, end_time, crew_id, vehicle_id FROM jobs"
        " WHERE scheduled_date = ?"
        " AND status IN ('scheduled', 'in_progress')"
        " AND start_time < ? AND ? < end_time"
        " AND ((? IS NOT NULL AND crew_id = ?) OR (? IS NOT NULL AND vehicle_id = ?))"
        " AND (? IS NULL OR id != ?) ORDER BY start_time, id",
        (
            scheduled_date.isoformat(),
            end_time,
            start_time,
            crew_id,
            crew_id,
            vehicle_id,
            vehicle_id,
            exclude_job_id,
            exclude_job_id,
        ),
    )
    for clash in clashes:
        if crew_id is not None and clash["crew_id"] == crew_id:
            label, code = "crew", "crew_conflict"
            value: int | None = crew_id
        else:
            label, code = "vehicle", "vehicle_conflict"
            value = vehicle_id
        raise ConflictError(
            f"{label} {value} is already booked on {clash['reference']} "
            f"({clash['start_time']}-{clash['end_time']}) on "
            f"{scheduled_date.isoformat()}",
            code=code,
        )
