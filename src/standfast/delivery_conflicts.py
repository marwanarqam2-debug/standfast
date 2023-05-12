"""Vehicle and driver conflict detection for deliveries.

Split from :mod:`standfast.deliveries` at the diary seam: this module
is the one place that knows a vehicle or driver cannot be promised to
two overlapping trips, whether the other promise is a delivery or a
job in the diary.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError
from standfast.jobs import check_diary_conflicts
from standfast.leave import crew_unavailability
from standfast.store import fetch_all, fetch_one


def check_delivery_conflicts(
    conn: sqlite3.Connection,
    *,
    scheduled_date: date,
    window_start: str,
    window_end: str,
    vehicle_id: int | None,
    driver_member_id: int | None,
    exclude_delivery_id: int | None = None,
    linked_job_id: int | None = None,
    exclude_delivery_ids: tuple[int, ...] = (),
) -> None:
    """Refuse overlapping promises for the same vehicle or driver.

    Two checks, one rule -- nobody is in two places at once:

    * against other live deliveries (planned, loaded, in transit) for
      the same vehicle or driver on the same date;
    * against the job diary, reusing :func:`standfast.jobs.
      check_diary_conflicts` for the vehicle and for the driver's
      crew, so a crew booked to erect cannot also be driving. The
      delivery's own linked job is excluded: attaching a delivery to
      its diary job is the normal case, not a clash.

    Back-to-back windows (one ends exactly when the next starts) do
    not overlap, matching the diary rule.
    """
    if vehicle_id is not None or driver_member_id is not None:
        excluded = tuple(
            dict.fromkeys(
                ([exclude_delivery_id] if exclude_delivery_id is not None else [])
                + list(exclude_delivery_ids)
            )
        )
        # Exclusions filter the small clash list in Python, not the SQL text.
        clashes = fetch_all(
            conn,
            "SELECT id, reference, window_start, window_end, vehicle_id,"
            " driver_member_id FROM deliveries"
            " WHERE scheduled_date = ?"
            " AND status IN ('planned', 'loaded', 'in_transit')"
            " AND window_start < ? AND ? < window_end"
            " AND ((? IS NOT NULL AND vehicle_id = ?)"
            "      OR (? IS NOT NULL AND driver_member_id = ?))"
            " ORDER BY window_start, id",
            (
                scheduled_date.isoformat(),
                window_end,
                window_start,
                vehicle_id,
                vehicle_id,
                driver_member_id,
                driver_member_id,
            ),
        )
        clashes = [c for c in clashes if int(c["id"]) not in excluded]
        for clash in clashes:
            if vehicle_id is not None and clash["vehicle_id"] == vehicle_id:
                label, code = "vehicle", "vehicle_conflict"
                value: int | None = vehicle_id
            else:
                label, code = "driver", "driver_conflict"
                value = driver_member_id
            raise ConflictError(
                f"{label} {value} is already booked on {clash['reference']} "
                f"({clash['window_start']}-{clash['window_end']}) on "
                f"{scheduled_date.isoformat()}",
                code=code,
            )
    driver_crew_id: int | None = None
    if driver_member_id is not None:
        member = fetch_one(
            conn, "SELECT crew_id FROM crew_members WHERE id = ?", (driver_member_id,)
        )
        driver_crew_id = int(member["crew_id"]) if member is not None else None
        if driver_crew_id is not None:
            away = [
                row
                for row in crew_unavailability(
                    conn, driver_crew_id, scheduled_date, window_start, window_end
                )
                if int(row["member_id"]) == driver_member_id
            ]
            if away:
                raise ConflictError(
                    f"driver {away[0]['member_name']} cannot drive"
                    f" {scheduled_date.isoformat()}: {away[0]['reason']}",
                    code="driver_unavailable",
                )
    check_diary_conflicts(
        conn,
        scheduled_date=scheduled_date,
        start_time=window_start,
        end_time=window_end,
        crew_id=driver_crew_id,
        vehicle_id=vehicle_id,
        exclude_job_id=linked_job_id,
    )
