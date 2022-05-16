"""Maintenance due reporting: what needs servicing, and how urgently."""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all
from standfast.validate import require_non_negative_int


def maintenance_due(
    db: Database,
    *,
    as_of: date | None = None,
    within_days: int = 30,
    within_km: int = 1000,
    include_all: bool = False,
) -> list[Row]:
    """Active schedules that are overdue or falling due soon.

    Boundaries match the planning block in
    :func:`standfast.maintenance.check_vehicle_maintenance`: a date
    service is due on its date and overdue the day after; a
    kilometre service is overdue once the odometer reaches its
    limit. ``due_soon`` means within ``within_days`` days or
    ``within_km`` kilometres. Overdue first (safety-critical ahead of
    routine at the same urgency), then soonest due.
    """
    require_non_negative_int(within_days, field="within days")
    require_non_negative_int(within_km, field="within km")
    today = as_of or date.today()
    with db.read() as conn:
        schedules = fetch_all(
            conn,
            "SELECT ms.*, v.registration AS vehicle_registration,"
            " v.odometer_km AS vehicle_odometer_km, y.name AS yard_name"
            " FROM maintenance_schedules ms"
            " LEFT JOIN vehicles v ON v.id = ms.vehicle_id"
            " LEFT JOIN yards y ON y.id = ms.yard_id"
            " WHERE ms.status = 'active' ORDER BY ms.id",
        )
    rows: list[Row] = []
    for schedule in schedules:
        days_until = (
            (date.fromisoformat(str(schedule["next_due_on"])) - today).days
            if schedule["next_due_on"] is not None
            else None
        )
        km_until = (
            int(schedule["next_due_km"]) - int(schedule["vehicle_odometer_km"] or 0)
            if schedule["next_due_km"] is not None
            else None
        )
        overdue = (days_until is not None and days_until < 0) or (
            km_until is not None and km_until <= 0
        )
        due_soon = not overdue and (
            (days_until is not None and days_until <= within_days)
            or (km_until is not None and km_until <= within_km)
        )
        if overdue:
            status = "overdue"
        elif due_soon:
            status = "due_soon"
        elif include_all:
            status = "ok"
        else:
            continue
        rows.append(
            {
                "schedule_id": int(schedule["id"]),
                "asset_kind": schedule["asset_kind"],
                "vehicle_id": schedule["vehicle_id"],
                "vehicle_registration": schedule["vehicle_registration"],
                "equipment_name": schedule["equipment_name"],
                "yard_name": schedule["yard_name"],
                "service_kind": schedule["service_kind"],
                "safety_critical": bool(schedule["safety_critical"]),
                "status": status,
                "next_due_on": schedule["next_due_on"],
                "days_until_due": days_until,
                "days_overdue": -days_until if days_until is not None and days_until < 0 else 0,
                "next_due_km": schedule["next_due_km"],
                "vehicle_odometer_km": schedule["vehicle_odometer_km"],
                "km_until_due": km_until,
                "last_done_on": schedule["last_done_on"],
                "last_done_km": schedule["last_done_km"],
            }
        )
    status_rank = {"overdue": 0, "due_soon": 1, "ok": 2}

    def sort_key(row: Row) -> tuple[int, int, int, int]:
        urgency = min(
            int(row["days_until_due"]) if row["days_until_due"] is not None else 10**9,
            int(row["km_until_due"]) if row["km_until_due"] is not None else 10**9,
        )
        return (
            status_rank[str(row["status"])],
            0 if row["safety_critical"] else 1,
            urgency,
            int(row["schedule_id"]),
        )

    rows.sort(key=sort_key)
    return rows
