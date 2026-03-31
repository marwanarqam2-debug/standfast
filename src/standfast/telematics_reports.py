"""Telematics reports: journeys, idling and fleet summary.

Journeys are reconstructed, not stored: a new journey starts
after a gap of more than sixty minutes between pings, or when
the ignition comes back on after being off. Distance is the
odometer delta (exact), duration is whole minutes between first
and last ping, and average speed is exact rational arithmetic
rounded for display. Idling counts intervals that start with
the ignition on and no movement -- reported speed zero, or an
unchanged odometer when no speed was recorded -- capped at
sixty minutes per interval so one overnight ping cannot claim
a day of idling.
"""

from __future__ import annotations

from datetime import date, datetime
from fractions import Fraction
from itertools import pairwise

from standfast.dates import parse_datetime
from standfast.errors import ValidationError
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all, filtered_rows
from standfast.telematics import straight_line_metres, vehicle_pings

JOURNEY_GAP_MINUTES = 60
IDLE_CAP_MINUTES = 60


def _minutes(start: Row, end: Row) -> int:
    delta = parse_datetime(str(end["recorded_at"])) - parse_datetime(str(start["recorded_at"]))
    return int(delta.total_seconds() // 60)


def _journey(pings: list[Row], registration: str) -> Row:
    first, last = pings[0], pings[-1]
    distance_km = int(last["odometer_km"]) - int(first["odometer_km"])
    minutes = _minutes(first, last)
    speeds = [int(p["speed_kmh_x10"]) for p in pings if p["speed_kmh_x10"] is not None]
    return {
        "registration": registration,
        "started_at": first["recorded_at"],
        "ended_at": last["recorded_at"],
        "pings": len(pings),
        "distance_km": distance_km,
        "duration_minutes": minutes,
        "average_kmh": (
            None if minutes == 0 else round(float(Fraction(distance_km * 60, minutes)), 1)
        ),
        "max_speed_kmh": None if not speeds else max(speeds) / 10,
        "straight_line_metres_estimate": straight_line_metres(
            int(first["latitude_e6"]),
            int(first["longitude_e6"]),
            int(last["latitude_e6"]),
            int(last["longitude_e6"]),
        ),
    }


def journeys(db: Database, *, vehicle_id: int | None = None) -> list[Row]:
    """Reconstructed journeys, oldest first, per vehicle."""
    with db.read() as conn:
        vehicles = filtered_rows(
            db,
            "SELECT id, registration FROM vehicles",
            filters={"id = ?": vehicle_id},
            suffix=" ORDER BY registration",
        )
        result: list[Row] = []
        for vehicle in vehicles:
            pings = vehicle_pings(conn, int(vehicle["id"]))
            current: list[Row] = []
            for ping in pings:
                if current:
                    gap = _minutes(current[-1], ping)
                    restarted = current[-1]["ignition"] == 0 and ping["ignition"] == 1
                    if gap > JOURNEY_GAP_MINUTES or restarted:
                        result.append(_journey(current, str(vehicle["registration"])))
                        current = []
                current.append(ping)
            if current:
                result.append(_journey(current, str(vehicle["registration"])))
    return result


def idle_report(db: Database, *, vehicle_id: int | None = None) -> Row:
    """Idling minutes per vehicle, intervals capped and stated."""
    with db.read() as conn:
        vehicles = filtered_rows(
            db,
            "SELECT id, registration FROM vehicles",
            filters={"id = ?": vehicle_id},
            suffix=" ORDER BY registration",
        )
        rows: list[Row] = []
        for vehicle in vehicles:
            pings = vehicle_pings(conn, int(vehicle["id"]))
            idle = 0
            intervals = 0
            tracked = 0
            for start, end in pairwise(pings):
                minutes = min(_minutes(start, end), IDLE_CAP_MINUTES)
                tracked += minutes
                stationary = (
                    start["speed_kmh_x10"] == 0
                    if start["speed_kmh_x10"] is not None
                    else start["odometer_km"] == end["odometer_km"]
                )
                if start["ignition"] == 1 and stationary:
                    idle += minutes
                    intervals += 1
            rows.append(
                {
                    "vehicle_id": vehicle["id"],
                    "registration": vehicle["registration"],
                    "pings": len(pings),
                    "idle_minutes": idle,
                    "idle_intervals": intervals,
                    "tracked_minutes": tracked,
                    "idle_bp": basis_points(idle, tracked),
                }
            )
    return {
        "vehicles": rows,
        "idle_minutes": sum(int(row["idle_minutes"]) for row in rows),
        "idle_cap_minutes": IDLE_CAP_MINUTES,
    }


def telematics_summary(db: Database, *, as_of: date, stale_days: int = 7) -> Row:
    """Per-vehicle ping coverage and staleness as of a date."""
    if stale_days < 0:
        raise ValidationError("stale days must not be negative", code="telematics_window_invalid")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT v.id AS vehicle_id, v.registration, v.status,"
            " v.odometer_km AS vehicle_odometer_km,"
            " COUNT(p.id) AS pings, MIN(p.recorded_at) AS first_ping_at,"
            " MAX(p.recorded_at) AS last_ping_at,"
            " MAX(p.odometer_km) AS ping_odometer_km"
            " FROM vehicles v LEFT JOIN vehicle_pings p ON p.vehicle_id = v.id"
            " GROUP BY v.id ORDER BY v.registration",
        )
    for row in rows:
        last = row["last_ping_at"]
        row["days_since_ping"] = (
            None if last is None else (as_of - parse_datetime(str(last)).date()).days
        )
        row["stale"] = last is None or int(row["days_since_ping"]) > stale_days
        row["odometer_variance_km"] = (
            None
            if row["ping_odometer_km"] is None
            else int(row["ping_odometer_km"]) - int(row["vehicle_odometer_km"])
        )
    return {
        "as_of": as_of.isoformat(),
        "stale_days": stale_days,
        "vehicles": rows,
        "vehicle_count": len(rows),
        "tracked_vehicles": sum(1 for row in rows if int(row["pings"]) > 0),
        "stale_vehicles": sum(1 for row in rows if row["stale"]),
        "pings": sum(int(row["pings"]) for row in rows),
    }


def stale_vehicles(db: Database, *, as_of: datetime, stale_days: int = 7) -> list[Row]:
    """Active vehicles with no ping inside the stale window."""
    summary = telematics_summary(db, as_of=as_of.date(), stale_days=stale_days)
    return [row for row in summary["vehicles"] if row["stale"] and row["status"] == "active"]
