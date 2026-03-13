"""Vehicle telematics pings: recorded by hand, checked exactly.

A ping says a vehicle was at a place at a minute with an odometer
reading. Recording one checks it against its neighbours in time:
the odometer never runs backwards, the implied speed between
pings never exceeds a stated ceiling, and the road distance the
odometer claims is never shorter than the straight line between
the coordinates (beyond a stated GPS tolerance) -- a vehicle
cannot travel less than the crow flies. Coordinates and speed
arrive as decimal text and are stored as exact integers
(microdegrees, tenths of a km/h); extra precision refuses rather
than rounding silently. The straight-line distance itself is a
haversine estimate and is labelled as such wherever it surfaces.
"""

from __future__ import annotations

import math
import sqlite3
from datetime import datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from standfast.dates import format_datetime, parse_datetime
from standfast.errors import ConflictError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import optional_text, require_actor, require_non_negative_int

MAX_PLAUSIBLE_KMH = 160
GPS_TOLERANCE_METRES = 500
PING_SOURCES = ("manual", "csv")


def _exact_scaled(text: str, *, scale: int, field: str) -> int:
    """Decimal text to an exact scaled integer, refusing extra digits."""
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValidationError(
            f"{field} must be a decimal number: {text!r}", code="telematics_number_invalid"
        ) from None
    scaled = value * scale
    if scaled != scaled.to_integral_value():
        raise ValidationError(
            f"{field} has more precision than Standfast stores exactly: {text!r}",
            code="telematics_precision",
        )
    return int(scaled)


def parse_latitude(text: str) -> int:
    value = _exact_scaled(text, scale=1_000_000, field="latitude")
    if not -90_000_000 <= value <= 90_000_000:
        raise ValidationError(f"latitude out of range: {text!r}", code="telematics_latitude")
    return value


def parse_longitude(text: str) -> int:
    value = _exact_scaled(text, scale=1_000_000, field="longitude")
    if not -180_000_000 <= value <= 180_000_000:
        raise ValidationError(f"longitude out of range: {text!r}", code="telematics_longitude")
    return value


def parse_speed(text: str) -> int:
    value = _exact_scaled(text, scale=10, field="speed kmh")
    if value < 0 or value > MAX_PLAUSIBLE_KMH * 10:
        raise ValidationError(
            f"speed must be between 0 and {MAX_PLAUSIBLE_KMH} km/h: {text!r}",
            code="telematics_speed",
        )
    return value


def straight_line_metres(lat1_e6: int, lon1_e6: int, lat2_e6: int, lon2_e6: int) -> int:
    """Haversine straight-line estimate in whole metres (labelled)."""
    lat1, lon1, lat2, lon2 = (
        math.radians(v / 1_000_000) for v in (lat1_e6, lon1_e6, lat2_e6, lon2_e6)
    )
    hav = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return round(2 * 6_371_000 * math.asin(min(1.0, math.sqrt(hav))))


def _check_leg(earlier: Row, later: Row) -> str | None:
    """Why the leg earlier->later is implausible, or ``None``."""
    minutes = int(
        (
            parse_datetime(str(later["recorded_at"])) - parse_datetime(str(earlier["recorded_at"]))
        ).total_seconds()
        // 60
    )
    delta_km = int(later["odometer_km"]) - int(earlier["odometer_km"])
    if delta_km < 0:
        return (
            f"odometer runs backwards: {earlier['odometer_km']} km at"
            f" {earlier['recorded_at']} then {later['odometer_km']} km at"
            f" {later['recorded_at']}"
        )
    if minutes == 0:
        if delta_km or (earlier["latitude_e6"], earlier["longitude_e6"]) != (
            later["latitude_e6"],
            later["longitude_e6"],
        ):
            return "two pings in the same minute disagree on place or odometer"
        return None
    implied_kmh = Fraction(delta_km * 60, minutes)
    if implied_kmh > MAX_PLAUSIBLE_KMH:
        return (
            f"implied speed {float(implied_kmh):.1f} km/h between"
            f" {earlier['recorded_at']} and {later['recorded_at']}"
            f" exceeds {MAX_PLAUSIBLE_KMH} km/h"
        )
    straight = straight_line_metres(
        int(earlier["latitude_e6"]),
        int(earlier["longitude_e6"]),
        int(later["latitude_e6"]),
        int(later["longitude_e6"]),
    )
    if delta_km * 1000 + GPS_TOLERANCE_METRES < straight:
        return (
            f"odometer claims {delta_km} km but the straight line is"
            f" about {straight} m between {earlier['recorded_at']}"
            f" and {later['recorded_at']}"
        )
    return None


def plausibility(conn: sqlite3.Connection, candidate: Row) -> str | None:
    """Check a candidate ping against its time neighbours."""
    previous = fetch_one(
        conn,
        "SELECT * FROM vehicle_pings WHERE vehicle_id = ? AND recorded_at <= ?"
        " ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (candidate["vehicle_id"], candidate["recorded_at"]),
    )
    following = fetch_one(
        conn,
        "SELECT * FROM vehicle_pings WHERE vehicle_id = ? AND recorded_at >= ?"
        " ORDER BY recorded_at, id LIMIT 1",
        (candidate["vehicle_id"], candidate["recorded_at"]),
    )
    if previous is not None:
        reason = _check_leg(previous, candidate)
        if reason is not None:
            return reason
    if following is not None:
        return _check_leg(candidate, following)
    return None


def _present(row: Row) -> Row:
    row["latitude"] = f"{int(row['latitude_e6']) / 1_000_000:.6f}"
    row["longitude"] = f"{int(row['longitude_e6']) / 1_000_000:.6f}"
    row["speed_kmh"] = None if row["speed_kmh_x10"] is None else int(row["speed_kmh_x10"]) / 10
    row["ignition_on"] = None if row["ignition"] is None else bool(row["ignition"])
    return row


def insert_ping(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    vehicle_id: int,
    recorded_at: datetime,
    odometer_km: int,
    latitude_e6: int,
    longitude_e6: int,
    speed_kmh_x10: int | None,
    ignition: bool | None,
    source: str,
    notes: str | None,
) -> Row:
    """Insert one checked ping inside the caller's transaction."""
    candidate: Row = {
        "vehicle_id": vehicle_id,
        "recorded_at": format_datetime(recorded_at),
        "odometer_km": odometer_km,
        "latitude_e6": latitude_e6,
        "longitude_e6": longitude_e6,
    }
    reason = plausibility(conn, candidate)
    if reason is not None:
        raise ValidationError(reason, code="telematics_implausible")
    try:
        cursor = conn.execute(
            "INSERT INTO vehicle_pings (vehicle_id, recorded_at, odometer_km,"
            " latitude_e6, longitude_e6, speed_kmh_x10, ignition, source, notes,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                vehicle_id,
                candidate["recorded_at"],
                odometer_km,
                latitude_e6,
                longitude_e6,
                speed_kmh_x10,
                None if ignition is None else int(ignition),
                source,
                notes,
                actor,
                db.now_iso(),
            ),
        )
    except sqlite3.IntegrityError:
        raise ConflictError(
            "an identical ping already exists for this vehicle, minute and odometer",
            code="telematics_duplicate",
        ) from None
    ping_id = int(cursor.lastrowid or 0)
    db.audit(
        conn,
        actor,
        "telematics.ping_record",
        "vehicle_ping",
        ping_id,
        {"vehicle_id": vehicle_id, "source": source},
    )
    return _present(
        require_row(
            conn,
            "SELECT * FROM vehicle_pings WHERE id = ?",
            (ping_id,),
            "ping vanished",
            code="telematics_not_found",
        )
    )


def record_ping(
    db: Database,
    *,
    actor: str,
    vehicle_id: int,
    recorded_at: datetime,
    odometer_km: int,
    latitude: str,
    longitude: str,
    speed_kmh: str | None = None,
    ignition: bool | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_non_negative_int(odometer_km, field="odometer km")
    with db.transaction() as conn:
        require_row(
            conn,
            "SELECT id FROM vehicles WHERE id = ?",
            (vehicle_id,),
            f"vehicle {vehicle_id} does not exist",
            code="vehicle_not_found",
        )
        return insert_ping(
            db,
            conn,
            actor=actor,
            vehicle_id=vehicle_id,
            recorded_at=recorded_at,
            odometer_km=odometer_km,
            latitude_e6=parse_latitude(latitude),
            longitude_e6=parse_longitude(longitude),
            speed_kmh_x10=parse_speed(speed_kmh) if speed_kmh is not None else None,
            ignition=ignition,
            source="manual",
            notes=optional_text(notes, field="notes"),
        )


def list_pings(
    db: Database,
    *,
    vehicle_id: int | None = None,
    recorded_from: datetime | None = None,
    recorded_to: datetime | None = None,
) -> list[Row]:
    rows = filtered_rows(
        db,
        "SELECT p.*, v.registration FROM vehicle_pings p JOIN vehicles v ON v.id = p.vehicle_id",
        filters={
            "p.vehicle_id = ?": vehicle_id,
            "p.recorded_at >= ?": format_datetime(recorded_from) if recorded_from else None,
            "p.recorded_at <= ?": format_datetime(recorded_to) if recorded_to else None,
        },
        suffix=" ORDER BY p.vehicle_id, p.recorded_at, p.id",
    )
    return [_present(row) for row in rows]


def vehicle_pings(conn: sqlite3.Connection, vehicle_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM vehicle_pings WHERE vehicle_id = ? ORDER BY recorded_at, id",
        (vehicle_id,),
    )
