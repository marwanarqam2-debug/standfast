"""Fuel and mileage log: what a vehicle costs to run per kilometre.

Consumption is only meaningful full-tank to full-tank, so the
report computes litres/100km and cost/km over full-tank segments
and says plainly when there are not two full tanks to measure
between. Odometer readings never go backwards within a vehicle.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor


def log_fuel(
    db: Database,
    *,
    actor: str,
    vehicle_id: int,
    logged_on: date,
    odometer_km: int,
    litres_millilitres: int,
    cost_cents: int,
    full_tank: bool = False,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    if odometer_km < 0:
        raise ValidationError("odometer cannot be negative", code="fuel_odometer_invalid")
    if litres_millilitres <= 0:
        raise ValidationError("fuel quantity must be positive", code="fuel_quantity_invalid")
    if cost_cents < 0:
        raise ValidationError("fuel cost cannot be negative", code="fuel_cost_invalid")
    with db.transaction() as conn:
        vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
        if vehicle is None:
            raise NotFoundError(f"vehicle {vehicle_id} does not exist", code="vehicle_not_found")
        latest = fetch_one(
            conn,
            "SELECT MAX(odometer_km) AS km FROM fuel_logs WHERE vehicle_id = ?",
            (vehicle_id,),
        )
        if latest and latest["km"] is not None and odometer_km < int(latest["km"]):
            raise ConflictError(
                f"odometer {odometer_km} km is below the last logged"
                f" {latest['km']} km for {vehicle['registration']}",
                code="fuel_odometer_rollback",
            )
        cursor = conn.execute(
            "INSERT INTO fuel_logs (vehicle_id, logged_on, odometer_km,"
            " litres_millilitres, cost_cents, full_tank, notes, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                vehicle_id,
                logged_on.isoformat(),
                odometer_km,
                litres_millilitres,
                cost_cents,
                1 if full_tank else 0,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        log_id = int(cursor.lastrowid or 0)
        if odometer_km > int(vehicle["odometer_km"]):
            conn.execute(
                "UPDATE vehicles SET odometer_km = ? WHERE id = ?", (odometer_km, vehicle_id)
            )
        db.audit(
            conn,
            actor=actor,
            action="fuel.log",
            entity_type="vehicle",
            entity_id=vehicle_id,
            detail={
                "fuel_log_id": log_id,
                "odometer_km": odometer_km,
                "litres_millilitres": litres_millilitres,
                "cost_cents": cost_cents,
                "full_tank": full_tank,
            },
        )
        row = fetch_one(
            conn,
            "SELECT f.*, v.registration AS vehicle_registration FROM fuel_logs f"
            " JOIN vehicles v ON v.id = f.vehicle_id WHERE f.id = ?",
            (log_id,),
        )
    assert row is not None
    return row


def list_fuel_logs(db: Database, *, vehicle_id: int | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT f.*, v.registration AS vehicle_registration FROM fuel_logs f"
            " JOIN vehicles v ON v.id = f.vehicle_id"
            " WHERE (? IS NULL OR f.vehicle_id = ?)"
            " ORDER BY f.logged_on, f.odometer_km, f.id",
            (vehicle_id, vehicle_id),
        )


def _segment(rows: list[Row]) -> Row | None:
    """Full-tank to full-tank consumption over ordered log rows."""
    full = [index for index, row in enumerate(rows) if row["full_tank"]]
    if len(full) < 2:
        return None
    start, end = full[0], full[-1]
    distance_km = int(rows[end]["odometer_km"]) - int(rows[start]["odometer_km"])
    if distance_km <= 0:
        return None
    # Fuel bought after the opening full tank, up to and including
    # the closing fill, is what the segment burned.
    burned_ml = sum(int(row["litres_millilitres"]) for row in rows[start + 1 : end + 1])
    cost_cents = sum(int(row["cost_cents"]) for row in rows[start + 1 : end + 1])
    litres_per_100km = Fraction(burned_ml, 10 * distance_km)
    return {
        "from_odometer_km": int(rows[start]["odometer_km"]),
        "to_odometer_km": int(rows[end]["odometer_km"]),
        "distance_km": distance_km,
        "fuel_burned_millilitres": burned_ml,
        "fuel_cost_cents": cost_cents,
        "litres_per_100km": round(float(litres_per_100km), 2),
        "cost_per_km_cents": round(float(Fraction(cost_cents, distance_km)), 2),
    }


def fuel_report(db: Database, *, vehicle_id: int | None = None) -> list[Row]:
    """Per-vehicle totals plus full-tank consumption where measurable."""
    logs = list_fuel_logs(db, vehicle_id=vehicle_id)
    by_vehicle: dict[int, list[Row]] = {}
    for row in logs:
        by_vehicle.setdefault(int(row["vehicle_id"]), []).append(row)
    report: list[Row] = []
    for vid, rows in sorted(by_vehicle.items()):
        segment = _segment(rows)
        report.append(
            {
                "vehicle_id": vid,
                "vehicle_registration": rows[0]["vehicle_registration"],
                "fills": len(rows),
                "total_litres_millilitres": sum(int(row["litres_millilitres"]) for row in rows),
                "total_cost_cents": sum(int(row["cost_cents"]) for row in rows),
                "first_odometer_km": int(rows[0]["odometer_km"]),
                "last_odometer_km": int(rows[-1]["odometer_km"]),
                "consumption": segment,
                "consumption_note": (
                    None if segment else "needs two full-tank fills to measure consumption"
                ),
            }
        )
    return report


def fuel_monthly_report(db: Database, *, year: int) -> list[Row]:
    """Fuel cost and volume by calendar month for one year.

    Months with no fills are included at zero so a chart or a
    budget comparison never has to guess whether a gap means
    "nothing bought" or "not recorded".
    """
    if year < 2000 or year > 2100:
        raise ValidationError(f"year {year} is out of range", code="fuel_year")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT substr(logged_on, 6, 2) AS month, COUNT(*) AS fills,"
            " COALESCE(SUM(litres_millilitres), 0) AS litres_millilitres,"
            " COALESCE(SUM(cost_cents), 0) AS cost_cents"
            " FROM fuel_logs WHERE substr(logged_on, 1, 4) = ?"
            " GROUP BY month",
            (str(year),),
        )
    by_month = {int(row["month"]): row for row in rows}
    return [
        {
            "year": year,
            "month": month,
            "fills": int(by_month[month]["fills"]) if month in by_month else 0,
            "litres_millilitres": (
                int(by_month[month]["litres_millilitres"]) if month in by_month else 0
            ),
            "cost_cents": int(by_month[month]["cost_cents"]) if month in by_month else 0,
        }
        for month in range(1, 13)
    ]
