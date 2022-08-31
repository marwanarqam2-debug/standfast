"""Maintenance due analytics: what needs servicing, and how urgently.

Rewritten when reporting consolidated into :mod:`standfast.analytics`:
urgency, status and ordering are computed in SQL instead of loading
every schedule and sorting in Python. Boundaries match the planning
block in :func:`standfast.maintenance.check_vehicle_maintenance`: a
date service is due on its date and overdue the day after; a
kilometre service is overdue once the odometer reaches its limit.
"""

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
    """Active schedules overdue or falling due soon, most urgent first.

    ``due_soon`` means within ``within_days`` days or ``within_km``
    kilometres. Overdue first (safety-critical ahead of routine at
    the same urgency), then soonest due.
    """
    require_non_negative_int(within_days, field="within days")
    require_non_negative_int(within_km, field="within km")
    today = (as_of or date.today()).isoformat()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "WITH due AS ("
            " SELECT ms.id AS schedule_id, ms.asset_kind, ms.vehicle_id,"
            "  v.registration AS vehicle_registration, ms.equipment_name,"
            "  y.name AS yard_name, ms.service_kind, ms.safety_critical,"
            "  ms.next_due_on,"
            "  CAST(julianday(ms.next_due_on) - julianday(?) AS INTEGER) AS days_until_due,"
            "  ms.next_due_km, v.odometer_km AS vehicle_odometer_km,"
            "  ms.next_due_km - COALESCE(v.odometer_km, 0) AS km_until_due,"
            "  ms.last_done_on, ms.last_done_km"
            " FROM maintenance_schedules ms"
            " LEFT JOIN vehicles v ON v.id = ms.vehicle_id"
            " LEFT JOIN yards y ON y.id = ms.yard_id"
            " WHERE ms.status = 'active'),"
            " classified AS ("
            " SELECT *, CASE"
            "   WHEN days_until_due < 0 OR km_until_due <= 0 THEN 'overdue'"
            "   WHEN days_until_due <= ? OR km_until_due <= ? THEN 'due_soon'"
            "   ELSE 'ok' END AS status FROM due)"
            " SELECT schedule_id, asset_kind, vehicle_id, vehicle_registration,"
            "  equipment_name, yard_name, service_kind, safety_critical, status,"
            "  next_due_on, days_until_due,"
            "  CASE WHEN days_until_due < 0 THEN -days_until_due ELSE 0 END AS days_overdue,"
            "  next_due_km, vehicle_odometer_km, km_until_due, last_done_on, last_done_km"
            " FROM classified WHERE (? OR status != 'ok')"
            " ORDER BY CASE status WHEN 'overdue' THEN 0 WHEN 'due_soon' THEN 1 ELSE 2 END,"
            "  safety_critical DESC,"
            "  MIN(COALESCE(days_until_due, 1000000000), COALESCE(km_until_due, 1000000000)),"
            "  schedule_id",
            (today, within_days, within_km, int(include_all)),
        )
    for row in rows:
        row["schedule_id"] = int(row["schedule_id"])
        row["safety_critical"] = bool(row["safety_critical"])
        for key in ("days_until_due", "days_overdue", "km_until_due"):
            row[key] = int(row[key]) if row[key] is not None else None
        if row["days_overdue"] is None:
            row["days_overdue"] = 0
    return rows
