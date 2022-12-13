"""Utilisation analytics: how hard the fleet, crews and vehicles work.

A hire occupies its units from ``start_date`` up to but not including
its end (actual end once back, otherwise expected end) -- the same
half-open interval billing uses. Draft and cancelled hires never
occupy anything. Denominators are stated in every report: fleet
utilisation is unit-days over serviceable stock (owned minus
damaged minus lost, as it stands now) times days in range; crew and
vehicle utilisation is booked diary minutes over weekdays in range
times ``minutes_per_day``. Ratios are integer basis points.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.analytics.common import basis_points, require_range
from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one

MAX_SERIES_DAYS = 366


def _weekdays(date_from: date, date_to: date) -> int:
    days = (date_to - date_from).days + 1
    full_weeks, remainder = divmod(days, 7)
    count = full_weeks * 5
    for offset in range(remainder):
        if (date_from + timedelta(days=full_weeks * 7 + offset)).weekday() < 5:
            count += 1
    return count


def _check_minutes_per_day(minutes_per_day: int) -> int:
    if minutes_per_day <= 0 or minutes_per_day > 24 * 60:
        raise ValidationError("minutes per day must be between 1 and 1440", code="int_out_of_range")
    return minutes_per_day


def hire_utilisation_series(db: Database, *, date_from: date, date_to: date) -> Row:
    """Units out and active hires for every day in the range."""
    require_range(date_from, date_to, max_days=MAX_SERIES_DAYS)
    with db.read() as conn:
        stock = fetch_one(
            conn,
            "SELECT COALESCE(SUM(stock_total - stock_damaged - stock_lost), 0)"
            " AS serviceable FROM components WHERE status = 'active'",
        )
        rows = fetch_all(
            conn,
            "WITH RECURSIVE days(day) AS ("
            " SELECT ? UNION ALL SELECT date(day, '+1 day') FROM days WHERE day < ?)"
            " SELECT d.day AS date,"
            "  COALESCE(SUM(hl.quantity), 0) AS units_out,"
            "  COUNT(DISTINCT h.id) AS active_hires"
            " FROM days d"
            " LEFT JOIN hires h ON h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
            "   AND h.start_date <= d.day"
            "   AND COALESCE(h.actual_end_date, h.expected_end_date) > d.day"
            " LEFT JOIN hire_lines hl ON hl.hire_id = h.id"
            " GROUP BY d.day ORDER BY d.day",
            (date_from.isoformat(), date_to.isoformat()),
        )
    serviceable = int(stock["serviceable"]) if stock else 0
    days = [
        {
            "date": row["date"],
            "units_out": int(row["units_out"]),
            "active_hires": int(row["active_hires"]),
            "utilisation_basis_points": basis_points(int(row["units_out"]), serviceable),
        }
        for row in rows
    ]
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "serviceable_stock": serviceable,
        "days": days,
        "peak_units_out": max((day["units_out"] for day in days), default=0),
        "average_units_out": round(sum(day["units_out"] for day in days) / len(days), 2)
        if days
        else 0,
    }


def fleet_utilisation(db: Database, *, date_from: date, date_to: date) -> Row:
    """Per-component and per-category utilisation over the range.

    ``unit_days`` integrates units out over the days they were out
    (clipped to the range); utilisation divides by serviceable stock
    times days in range, so 10000bp means every serviceable unit was
    out every day.
    """
    require_range(date_from, date_to)
    range_days = (date_to - date_from).days + 1
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.sku, c.name AS component_name, c.category,"
            " c.stock_total - c.stock_damaged - c.stock_lost AS serviceable,"
            " COALESCE(SUM(hl.quantity * MAX(0,"
            "   CAST(julianday(MIN(COALESCE(h.actual_end_date, h.expected_end_date),"
            "        date(?, '+1 day')))"
            "      - julianday(MAX(h.start_date, ?)) AS INTEGER))), 0) AS unit_days,"
            " COUNT(DISTINCT h.id) AS hire_count"
            " FROM components c"
            " LEFT JOIN hire_lines hl ON hl.component_id = c.id"
            " LEFT JOIN hires h ON h.id = hl.hire_id"
            "   AND h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
            "   AND h.start_date <= ?"
            "   AND COALESCE(h.actual_end_date, h.expected_end_date) > ?"
            " WHERE c.status = 'active'"
            " GROUP BY c.id ORDER BY c.category, c.sku",
            (
                date_to.isoformat(),
                date_from.isoformat(),
                date_to.isoformat(),
                date_from.isoformat(),
            ),
        )
    components = []
    for row in rows:
        serviceable = int(row["serviceable"])
        unit_days = int(row["unit_days"])
        components.append(
            {
                "sku": row["sku"],
                "component_name": row["component_name"],
                "category": row["category"],
                "serviceable_stock": serviceable,
                "unit_days": unit_days,
                "hire_count": int(row["hire_count"]),
                "average_units_out": round(unit_days / range_days, 2),
                "utilisation_basis_points": basis_points(unit_days, serviceable * range_days),
            }
        )
    categories: dict[str, Row] = {}
    for component in components:
        bucket = categories.setdefault(
            str(component["category"]),
            {"category": component["category"], "serviceable_stock": 0, "unit_days": 0},
        )
        bucket["serviceable_stock"] += int(component["serviceable_stock"])
        bucket["unit_days"] += int(component["unit_days"])
    category_rows = [
        {
            **bucket,
            "utilisation_basis_points": basis_points(
                int(bucket["unit_days"]), int(bucket["serviceable_stock"]) * range_days
            ),
        }
        for bucket in sorted(categories.values(), key=lambda item: str(item["category"]))
    ]
    total_serviceable = sum(c["serviceable_stock"] for c in components)
    total_unit_days = sum(c["unit_days"] for c in components)
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "range_days": range_days,
        "components": components,
        "categories": category_rows,
        "serviceable_stock": total_serviceable,
        "unit_days": total_unit_days,
        "utilisation_basis_points": basis_points(total_unit_days, total_serviceable * range_days),
    }


def crew_utilisation(
    db: Database, *, date_from: date, date_to: date, minutes_per_day: int = 480
) -> Row:
    """Booked diary minutes per crew against weekday capacity.

    ``actual_minutes`` is approved/paid timesheet worked time
    (standard/overtime/travel/training) for the crew's members in the
    range; ``actual_vs_booked_basis_points`` is null when nothing was
    booked, never a fabricated ratio.
    """
    require_range(date_from, date_to)
    _check_minutes_per_day(minutes_per_day)
    capacity = _weekdays(date_from, date_to) * minutes_per_day
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT cr.id AS crew_id, cr.name AS crew_name, cr.status,"
            " (SELECT COUNT(*) FROM crew_members m WHERE m.crew_id = cr.id"
            "   AND m.active = 1) AS active_members,"
            " COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN"
            "   CAST((julianday('2000-01-01 ' || j.end_time)"
            "     - julianday('2000-01-01 ' || j.start_time)) * 1440 + 0.5"
            "     AS INTEGER) ELSE 0 END), 0) AS booked_minutes,"
            " COALESCE(SUM(CASE WHEN j.status = 'completed' THEN"
            "   CAST((julianday('2000-01-01 ' || j.end_time)"
            "     - julianday('2000-01-01 ' || j.start_time)) * 1440 + 0.5"
            "     AS INTEGER) ELSE 0 END), 0) AS completed_minutes,"
            " COUNT(j.id) AS job_count,"
            " COALESCE(SUM(CASE WHEN j.status = 'completed' THEN 1 ELSE 0 END), 0)"
            "   AS completed_jobs,"
            " COUNT(DISTINCT j.scheduled_date) AS active_days,"
            " COALESCE((SELECT SUM(e.minutes) FROM timesheet_entries e"
            "   JOIN timesheets t ON t.id = e.timesheet_id"
            "   JOIN crew_members m ON m.id = t.member_id"
            "   WHERE m.crew_id = cr.id AND t.status IN ('approved', 'paid')"
            "   AND e.kind IN ('standard', 'overtime', 'travel', 'training')"
            "   AND e.entry_date BETWEEN ? AND ?), 0) AS actual_minutes"
            " FROM crews cr LEFT JOIN jobs j ON j.crew_id = cr.id"
            "   AND j.status != 'cancelled' AND j.scheduled_date BETWEEN ? AND ?"
            " GROUP BY cr.id ORDER BY booked_minutes DESC, cr.name",
            (
                date_from.isoformat(),
                date_to.isoformat(),
                date_from.isoformat(),
                date_to.isoformat(),
            ),
        )
    crews = [
        {
            "crew_id": int(row["crew_id"]),
            "crew_name": row["crew_name"],
            "status": row["status"],
            "active_members": int(row["active_members"]),
            "booked_minutes": int(row["booked_minutes"]),
            "completed_minutes": int(row["completed_minutes"]),
            "job_count": int(row["job_count"]),
            "completed_jobs": int(row["completed_jobs"]),
            "active_days": int(row["active_days"]),
            "utilisation_basis_points": basis_points(int(row["booked_minutes"]), capacity),
            "actual_minutes": int(row["actual_minutes"]),
            "actual_vs_booked_basis_points": (
                basis_points(int(row["actual_minutes"]), int(row["booked_minutes"]))
                if int(row["booked_minutes"])
                else None
            ),
        }
        for row in rows
    ]
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "weekdays": _weekdays(date_from, date_to),
        "minutes_per_day": minutes_per_day,
        "capacity_minutes": capacity,
        "crews": crews,
    }


def vehicle_utilisation(
    db: Database, *, date_from: date, date_to: date, minutes_per_day: int = 480
) -> Row:
    """Booked minutes per vehicle: diary jobs plus delivery windows."""
    require_range(date_from, date_to)
    _check_minutes_per_day(minutes_per_day)
    capacity = _weekdays(date_from, date_to) * minutes_per_day
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT v.id AS vehicle_id, v.registration, v.kind, v.status,"
            " COALESCE((SELECT SUM(CAST((julianday('2000-01-01 ' || j.end_time)"
            "   - julianday('2000-01-01 ' || j.start_time)) * 1440 + 0.5"
            "   AS INTEGER)) FROM jobs j"
            "   WHERE j.vehicle_id = v.id AND j.status != 'cancelled'"
            "   AND j.scheduled_date BETWEEN ? AND ?), 0) AS job_minutes,"
            " (SELECT COUNT(*) FROM jobs j WHERE j.vehicle_id = v.id"
            "   AND j.status != 'cancelled' AND j.scheduled_date BETWEEN ? AND ?)"
            "   AS job_count,"
            " COALESCE((SELECT SUM(CAST((julianday('2000-01-01 ' || d.window_end)"
            "   - julianday('2000-01-01 ' || d.window_start)) * 1440 + 0.5"
            "   AS INTEGER)) FROM deliveries d"
            "   WHERE d.vehicle_id = v.id AND d.status != 'cancelled'"
            "   AND d.scheduled_date BETWEEN ? AND ?), 0) AS delivery_minutes,"
            " (SELECT COUNT(*) FROM deliveries d WHERE d.vehicle_id = v.id"
            "   AND d.status != 'cancelled' AND d.scheduled_date BETWEEN ? AND ?)"
            "   AS delivery_count,"
            " COALESCE((SELECT SUM(distance_metres) FROM deliveries d"
            "   WHERE d.vehicle_id = v.id AND d.status = 'delivered'"
            "   AND d.scheduled_date BETWEEN ? AND ?), 0) AS delivered_distance_metres"
            " FROM vehicles v ORDER BY v.registration",
            (date_from.isoformat(), date_to.isoformat()) * 5,
        )
    vehicles = []
    for row in rows:
        booked = int(row["job_minutes"]) + int(row["delivery_minutes"])
        vehicles.append(
            {
                "vehicle_id": int(row["vehicle_id"]),
                "registration": row["registration"],
                "kind": row["kind"],
                "status": row["status"],
                "job_minutes": int(row["job_minutes"]),
                "job_count": int(row["job_count"]),
                "delivery_minutes": int(row["delivery_minutes"]),
                "delivery_count": int(row["delivery_count"]),
                "booked_minutes": booked,
                "delivered_distance_metres": int(row["delivered_distance_metres"]),
                "utilisation_basis_points": basis_points(booked, capacity),
            }
        )
    vehicles.sort(key=lambda row: (-int(row["booked_minutes"]), str(row["registration"])))
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "weekdays": _weekdays(date_from, date_to),
        "minutes_per_day": minutes_per_day,
        "capacity_minutes": capacity,
        "vehicles": vehicles,
    }
