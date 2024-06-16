"""Fleet reports: vehicle cost, licences, defects, inspection age.

Vehicle cost combines the three places money is recorded against a
vehicle -- fuel logs, maintenance service records (through their
schedules), and depreciation entries on assets linked to the
vehicle -- over a stated period, exact cents, with cost per
kilometre only when the odometer actually moved in the period
(``None`` otherwise, never a fabricated zero denominator).
"""

from __future__ import annotations

from datetime import date

from standfast.fleet import REQUIRED_CATEGORIES
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_date_range


def vehicle_cost_report(db: Database, *, period_start: date, period_end: date) -> list[Row]:
    require_date_range(period_start, period_end, start_field="period start", end_field="period end")
    start, end = period_start.isoformat(), period_end.isoformat()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT v.id AS vehicle_id, v.registration, v.kind, v.status,"
            " COALESCE((SELECT SUM(f.cost_cents) FROM fuel_logs f"
            "   WHERE f.vehicle_id = v.id AND f.logged_on BETWEEN ? AND ?), 0)"
            "   AS fuel_cents,"
            " COALESCE((SELECT SUM(f.litres_millilitres) FROM fuel_logs f"
            "   WHERE f.vehicle_id = v.id AND f.logged_on BETWEEN ? AND ?), 0)"
            "   AS fuel_millilitres,"
            " COALESCE((SELECT SUM(s.cost_cents) FROM service_records s"
            "   JOIN maintenance_schedules ms ON ms.id = s.schedule_id"
            "   WHERE ms.vehicle_id = v.id AND s.serviced_on BETWEEN ? AND ?), 0)"
            "   AS maintenance_cents,"
            " COALESCE((SELECT SUM(d.amount_cents) FROM depreciation_entries d"
            "   JOIN assets a ON a.id = d.asset_id"
            "   WHERE a.vehicle_id = v.id"
            "     AND d.period_month BETWEEN substr(?, 1, 7) AND substr(?, 1, 7)), 0)"
            "   AS depreciation_cents,"
            " (SELECT MIN(f.odometer_km) FROM fuel_logs f"
            "   WHERE f.vehicle_id = v.id AND f.logged_on BETWEEN ? AND ?)"
            "   AS odometer_start_km,"
            " (SELECT MAX(f.odometer_km) FROM fuel_logs f"
            "   WHERE f.vehicle_id = v.id AND f.logged_on BETWEEN ? AND ?)"
            "   AS odometer_end_km,"
            " (SELECT COUNT(*) FROM vehicle_defects d"
            "   WHERE d.vehicle_id = v.id AND d.status = 'open'"
            "     AND d.severity = 'critical') AS open_critical_defects"
            " FROM vehicles v ORDER BY v.registration",
            (start, end) * 6,
        )
    for row in rows:
        for key in (
            "fuel_cents",
            "fuel_millilitres",
            "maintenance_cents",
            "depreciation_cents",
            "open_critical_defects",
        ):
            row[key] = int(row[key])
        row["total_cents"] = (
            row["fuel_cents"] + row["maintenance_cents"] + row["depreciation_cents"]
        )
        start_km, end_km = row["odometer_start_km"], row["odometer_end_km"]
        distance = (
            int(end_km) - int(start_km) if start_km is not None and end_km is not None else None
        )
        row["distance_km"] = distance if distance and distance > 0 else None
        row["cost_per_km_millicents"] = (
            row["total_cents"] * 1000 // row["distance_km"] if row["distance_km"] else None
        )
        row["out_of_service"] = row["open_critical_defects"] > 0
    return rows


def licence_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Every driver-role member: licences held, expiry state, gaps.

    Members with no licence record are ``unrecorded`` (grandfathered
    by the gate, listed here so the gap is visible), expired and
    expiring-within-90-days are stated with exact dates.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        members = fetch_all(
            conn,
            "SELECT m.id AS member_id, m.name AS member_name, m.role,"
            " cr.name AS crew_name FROM crew_members m"
            " JOIN crews cr ON cr.id = m.crew_id"
            " WHERE m.active = 1 AND m.role = 'driver' ORDER BY m.name",
        )
        licences = fetch_all(
            conn,
            "SELECT * FROM driver_licences WHERE status = 'active' ORDER BY member_id, category",
        )
    by_member: dict[int, list[Row]] = {}
    for licence in licences:
        by_member.setdefault(int(licence["member_id"]), []).append(licence)
    rows: list[Row] = []
    for member in members:
        held = by_member.get(int(member["member_id"]), [])
        if not held:
            state = "unrecorded"
            earliest_expiry = None
        else:
            earliest_expiry = min(str(licence["expires_on"]) for licence in held)
            expiry = date.fromisoformat(earliest_expiry)
            if expiry < effective:
                state = "expired"
            elif (expiry - effective).days <= 90:
                state = "expiring_soon"
            else:
                state = "current"
        rows.append(
            {
                **member,
                "licences": [
                    {
                        "category": licence["category"],
                        "licence_number": licence["licence_number"],
                        "issued_on": licence["issued_on"],
                        "expires_on": licence["expires_on"],
                    }
                    for licence in held
                ],
                "categories": [str(licence["category"]) for licence in held],
                "earliest_expiry": earliest_expiry,
                "state": state,
                "can_drive_kinds": sorted(
                    kind
                    for kind, required in REQUIRED_CATEGORIES.items()
                    if any(
                        licence["category"] in required
                        and str(licence["issued_on"])
                        <= effective.isoformat()
                        <= str(licence["expires_on"])
                        for licence in held
                    )
                ),
            }
        )
    return rows


def defect_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open defects with age, worst severity and oldest first."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT d.*, v.registration, i.reference AS inspection_reference,"
            " i.inspected_on FROM vehicle_defects d"
            " JOIN vehicles v ON v.id = d.vehicle_id"
            " JOIN vehicle_inspections i ON i.id = d.inspection_id"
            " WHERE d.status = 'open'"
            " ORDER BY CASE d.severity WHEN 'critical' THEN 0"
            "   WHEN 'major' THEN 1 ELSE 2 END, i.inspected_on, d.id",
        )
    for row in rows:
        row["age_days"] = (effective - date.fromisoformat(str(row["inspected_on"]))).days
        row["out_of_service"] = row["severity"] == "critical"
    return rows


def inspection_age_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Last inspection per vehicle; never-inspected stated, not hidden."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT v.id AS vehicle_id, v.registration, v.kind, v.status,"
            " (SELECT MAX(i.inspected_on) FROM vehicle_inspections i"
            "   WHERE i.vehicle_id = v.id) AS last_inspected_on,"
            " (SELECT i.result FROM vehicle_inspections i"
            "   WHERE i.vehicle_id = v.id"
            "   ORDER BY i.inspected_on DESC, i.id DESC LIMIT 1) AS last_result,"
            " (SELECT COUNT(*) FROM vehicle_defects d"
            "   WHERE d.vehicle_id = v.id AND d.status = 'open') AS open_defects,"
            " (SELECT COUNT(*) FROM vehicle_defects d"
            "   WHERE d.vehicle_id = v.id AND d.status = 'open'"
            "     AND d.severity = 'critical') AS open_critical_defects"
            " FROM vehicles v WHERE v.status != 'retired' ORDER BY v.registration",
        )
    for row in rows:
        row["open_defects"] = int(row["open_defects"])
        row["open_critical_defects"] = int(row["open_critical_defects"])
        row["out_of_service"] = row["open_critical_defects"] > 0
        if row["last_inspected_on"] is None:
            row["state"] = "never_inspected"
            row["age_days"] = None
        else:
            age = (effective - date.fromisoformat(str(row["last_inspected_on"]))).days
            row["age_days"] = age
            row["state"] = "overdue" if age > 1 else "current"
    return rows
