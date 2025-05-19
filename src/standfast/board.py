"""Day and week boards: everything the yard must not miss, one view.

A board composes existing read models -- diary jobs, deliveries,
inspections due, permits expiring, maintenance due, crew away,
transfers in transit, policies expiring, routes, overdue snags,
inductions expiring, access items overdue, component tests
overdue, vehicles out of service, SLA-breached requests, weather
risk, subcontractor overcommitment and disposal lots closing -- for
one date (or a Monday week of dates). It computes nothing new and
writes nothing; each section is exactly what its own report returns,
so the board can never disagree with the underlying reports.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.analytics.maintenance import maintenance_due
from standfast.cross_hire_reports import cross_hire_overdue_report
from standfast.deliveries import list_deliveries
from standfast.diary import list_jobs
from standfast.errors import ValidationError
from standfast.fleet_reports import defect_report
from standfast.inspections import inspection_due
from standfast.insurance_reports import expired_policies, policy_expiry_report
from standfast.permits import permit_expiry_report
from standfast.request_reports import ageing_report
from standfast.site_access import access_overdue_report
from standfast.site_ops import induction_expiry_report
from standfast.site_snags import list_snags
from standfast.store import Database, Row, fetch_all
from standfast.subcontractor_capacity import capacity_calendar
from standfast.subcontractor_reports import subcontractor_expiry_report
from standfast.testing_reports import overdue_report as testing_overdue_report
from standfast.timesheets import monday_of
from standfast.transfer_reports import transfer_ageing
from standfast.weather_reports import job_weather_risk


def _crew_away(db: Database, on_date: date) -> list[Row]:
    with db.read() as conn:
        leave = fetch_all(
            conn,
            "SELECT m.name AS member_name, c.name AS crew_name, l.kind,"
            " l.starts_on, l.ends_on FROM leave_records l"
            " JOIN crew_members m ON m.id = l.member_id"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE l.status = 'approved' AND l.starts_on <= ? AND ? <= l.ends_on"
            " ORDER BY c.name, m.name",
            (on_date.isoformat(), on_date.isoformat()),
        )
        exceptions = fetch_all(
            conn,
            "SELECT m.name AS member_name, c.name AS crew_name, e.start_time,"
            " e.end_time, e.reason FROM availability_exceptions e"
            " JOIN crew_members m ON m.id = e.member_id"
            " JOIN crews c ON c.id = m.crew_id"
            " WHERE e.exception_date = ? ORDER BY c.name, m.name, e.id",
            (on_date.isoformat(),),
        )
    rows: list[Row] = [
        {
            "member_name": row["member_name"],
            "crew_name": row["crew_name"],
            "reason": f"on {row['kind']} leave {row['starts_on']} to {row['ends_on']}",
        }
        for row in leave
    ]
    rows.extend(
        {
            "member_name": row["member_name"],
            "crew_name": row["crew_name"],
            "reason": (
                f"unavailable {row['start_time']}-{row['end_time']}: {row['reason']}"
                if row["start_time"]
                else f"unavailable all day: {row['reason']}"
            ),
        }
        for row in exceptions
    )
    return rows


def _disposal_closing(db: Database, on_date: date) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT l.id, l.reference, l.title, l.reserve_cents, l.closes_on,"
            " (SELECT MAX(b.amount_cents) FROM disposal_bids b"
            "   WHERE b.lot_id = l.id AND b.status = 'active') AS highest_bid_cents"
            " FROM disposal_lots l WHERE l.status = 'open' AND l.closes_on = ?"
            " ORDER BY l.id",
            (on_date.isoformat(),),
        )


def day_board(db: Database, *, on_date: date) -> Row:
    """One date: jobs, deliveries, due inspections, expiring permits,
    maintenance due, and who is away. Counts mirror the sections."""
    jobs = [
        job
        for job in list_jobs(db, date_from=on_date, date_to=on_date)
        if job["status"] in ("scheduled", "in_progress", "completed")
    ]
    deliveries = [
        delivery
        for delivery in list_deliveries(db, date_from=on_date, date_to=on_date)
        if delivery["status"] in ("planned", "loaded", "in_transit", "completed")
    ]
    inspections = inspection_due(db, as_of=on_date)
    permits = permit_expiry_report(db, as_of=on_date, within_days=7)
    maintenance = maintenance_due(db, as_of=on_date, within_days=7)
    away = _crew_away(db, on_date)
    transfers = transfer_ageing(db, as_of=on_date)
    policies = policy_expiry_report(db, as_of=on_date, within_days=30)
    seen = {int(policy["id"]) for policy in policies}
    policies = policies + [
        policy for policy in expired_policies(db, as_of=on_date) if int(policy["id"]) not in seen
    ]
    cross_hire_overdue = cross_hire_overdue_report(db, as_of=on_date)
    subcontractor_expiry = subcontractor_expiry_report(db, as_of=on_date, within_days=30)
    with db.read() as conn:
        routes = fetch_all(
            conn,
            "SELECT r.id, r.reference, r.status, r.start_time,"
            " r.total_distance_metres, v.registration AS vehicle_registration,"
            " m.name AS driver_name,"
            " (SELECT COUNT(*) FROM route_stops s WHERE s.route_plan_id = r.id)"
            " AS stop_count FROM route_plans r"
            " LEFT JOIN vehicles v ON v.id = r.vehicle_id"
            " LEFT JOIN crew_members m ON m.id = r.driver_member_id"
            " WHERE r.plan_date = ? AND r.status IN ('draft', 'confirmed', 'completed')"
            " ORDER BY r.start_time, r.id",
            (on_date.isoformat(),),
        )
    snags_overdue = [row for row in list_snags(db, as_of=on_date) if row["overdue"]]
    # Table-driven sections: one list drives both the payload and its
    # counts, so a new section can never drift from its count.
    sections: list[tuple[str, list[Row]]] = [
        ("jobs", jobs),
        ("deliveries", deliveries),
        ("inspections_due", inspections),
        ("permits_expiring", permits),
        ("maintenance_due", maintenance),
        ("crew_away", away),
        ("transfers_in_transit", transfers),
        ("policies_expiring", policies),
        ("cross_hire_overdue", cross_hire_overdue),
        ("subcontractor_expiry", subcontractor_expiry),
        ("routes", routes),
        ("snags_overdue", snags_overdue),
        ("inductions_expiring", induction_expiry_report(db, as_of=on_date, within_days=14)),
        ("access_overdue", access_overdue_report(db, as_of=on_date)),
        ("testing_overdue", testing_overdue_report(db, as_of=on_date)),
        (
            "vehicles_out_of_service",
            [row for row in defect_report(db, as_of=on_date) if row["out_of_service"]],
        ),
        (
            "requests_sla_breached",
            [row for row in ageing_report(db, as_of=on_date) if row["sla_state"] == "breached"],
        ),
        (
            "weather_at_risk",
            [
                row
                for row in job_weather_risk(db, date_from=on_date, date_to=on_date)["jobs"]
                if row["risk"] == "at_risk"
            ],
        ),
        (
            "subcontractor_overcommitted",
            [
                entry
                for entry in capacity_calendar(db, date_from=on_date, date_to=on_date)["calendar"]
                if entry["overcommitted"]
            ],
        ),
        ("disposal_closing", _disposal_closing(db, on_date)),
    ]
    board: Row = {
        "date": on_date.isoformat(),
        "weekday": on_date.strftime("%A"),
        "counts": {key: len(rows) for key, rows in sections},
    }
    board.update(sections)
    return board


def week_board(db: Database, *, week_start: date) -> Row:
    """Seven day boards from a Monday, with week totals."""
    if week_start != monday_of(week_start):
        raise ValidationError(
            f"week start {week_start.isoformat()} is not a Monday;"
            f" the week containing it starts {monday_of(week_start).isoformat()}",
            code="timesheet_week_not_monday",
        )
    days = [day_board(db, on_date=week_start + timedelta(days=offset)) for offset in range(7)]
    totals: dict[str, int] = {}
    for day in days:
        for key, value in day["counts"].items():
            totals[key] = totals.get(key, 0) + int(value)
    return {
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "days": days,
        "counts": totals,
    }
