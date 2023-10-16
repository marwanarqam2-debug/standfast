"""Waste and carbon reports.

Diversion rate is diverted weight (recycling + reuse destinations)
over total recorded weight, in basis points, ``None`` when nothing
was consigned -- never a flattering invented 100%. Void consignments
are excluded everywhere.

Carbon is an *estimate*, labelled as such in every result: litres
of fuel logged times the ``environment.diesel_co2_grams_per_litre``
factor (default 2680 g/L, the standard diesel combustion factor).
It covers fuel burned, not embodied carbon or electricity, and the
factor used is stated in the output so the figure can be challenged.
Delivery distance is reported alongside, unconverted: turning
kilometres into carbon needs a vehicle assumption this system does
not make silently.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.money import round_half_up
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_date_range
from standfast.waste import DIVERTED_TYPES


def _range(from_date: date | None, to_date: date | None) -> tuple[str | None, str | None]:
    if from_date is not None and to_date is not None:
        require_date_range(from_date, to_date, start_field="from", end_field="to")
    return (
        from_date.isoformat() if from_date else None,
        to_date.isoformat() if to_date else None,
    )


def waste_summary(
    db: Database, *, from_date: date | None = None, to_date: date | None = None
) -> Row:
    start, end = _range(from_date, to_date)
    with db.read() as conn:
        totals = fetch_one(
            conn,
            "SELECT COUNT(*) AS consignments,"
            " COALESCE(SUM(weight_grams), 0) AS total_grams,"
            " COALESCE(SUM(CASE WHEN destination_type IN (?, ?)"
            "   THEN weight_grams ELSE 0 END), 0) AS diverted_grams,"
            " COALESCE(SUM(cost_cents), 0) AS cost_cents"
            " FROM waste_consignments WHERE status = 'recorded'"
            " AND (? IS NULL OR consigned_on >= ?) AND (? IS NULL OR consigned_on <= ?)",
            (*DIVERTED_TYPES, start, start, end, end),
        )
        hazardous = fetch_one(
            conn,
            "SELECT COALESCE(SUM(w.weight_grams), 0) AS grams"
            " FROM waste_consignments w JOIN waste_streams s ON s.id = w.stream_id"
            " WHERE w.status = 'recorded' AND s.hazardous = 1"
            " AND (? IS NULL OR w.consigned_on >= ?) AND (? IS NULL OR w.consigned_on <= ?)",
            (start, start, end, end),
        )
        by_stream = fetch_all(
            conn,
            "SELECT s.code AS stream_code, s.category, s.hazardous,"
            " COUNT(*) AS consignments, SUM(w.weight_grams) AS weight_grams,"
            " SUM(w.cost_cents) AS cost_cents"
            " FROM waste_consignments w JOIN waste_streams s ON s.id = w.stream_id"
            " WHERE w.status = 'recorded'"
            " AND (? IS NULL OR w.consigned_on >= ?) AND (? IS NULL OR w.consigned_on <= ?)"
            " GROUP BY s.code, s.category, s.hazardous ORDER BY weight_grams DESC, s.code",
            (start, start, end, end),
        )
        by_destination = fetch_all(
            conn,
            "SELECT destination_type, COUNT(*) AS consignments,"
            " SUM(weight_grams) AS weight_grams FROM waste_consignments"
            " WHERE status = 'recorded'"
            " AND (? IS NULL OR consigned_on >= ?) AND (? IS NULL OR consigned_on <= ?)"
            " GROUP BY destination_type ORDER BY weight_grams DESC, destination_type",
            (start, start, end, end),
        )
        by_carrier = fetch_all(
            conn,
            "SELECT carrier_name, COUNT(*) AS consignments,"
            " SUM(weight_grams) AS weight_grams, SUM(cost_cents) AS cost_cents"
            " FROM waste_consignments WHERE status = 'recorded'"
            " AND (? IS NULL OR consigned_on >= ?) AND (? IS NULL OR consigned_on <= ?)"
            " GROUP BY carrier_name ORDER BY weight_grams DESC, carrier_name",
            (start, start, end, end),
        )
    assert totals is not None and hazardous is not None
    total_grams = int(totals["total_grams"])
    diverted_grams = int(totals["diverted_grams"])
    return {
        "from_date": start,
        "to_date": end,
        "consignments": int(totals["consignments"]),
        "total_weight_grams": total_grams,
        "diverted_weight_grams": diverted_grams,
        "landfill_weight_grams": total_grams - diverted_grams,
        "diversion_rate_bp": (
            round_half_up(Fraction(diverted_grams * 10_000, total_grams)) if total_grams else None
        ),
        "hazardous_weight_grams": int(hazardous["grams"]),
        "cost_cents": int(totals["cost_cents"]),
        "by_stream": by_stream,
        "by_destination_type": by_destination,
        "by_carrier": by_carrier,
    }


def waste_monthly(
    db: Database, *, from_date: date | None = None, to_date: date | None = None
) -> list[Row]:
    start, end = _range(from_date, to_date)
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT substr(consigned_on, 1, 7) AS month, COUNT(*) AS consignments,"
            " SUM(weight_grams) AS weight_grams,"
            " SUM(CASE WHEN destination_type IN (?, ?)"
            "   THEN weight_grams ELSE 0 END) AS diverted_grams,"
            " SUM(cost_cents) AS cost_cents FROM waste_consignments"
            " WHERE status = 'recorded'"
            " AND (? IS NULL OR consigned_on >= ?) AND (? IS NULL OR consigned_on <= ?)"
            " GROUP BY month ORDER BY month",
            (*DIVERTED_TYPES, start, start, end, end),
        )


def carbon_report(
    db: Database, *, from_date: date | None = None, to_date: date | None = None
) -> Row:
    """Estimated CO2e from logged fuel, factor stated, distance alongside."""
    start, end = _range(from_date, to_date)
    factor = int(setting_value(db, "environment.diesel_co2_grams_per_litre"))
    with db.read() as conn:
        fuel = fetch_one(
            conn,
            "SELECT COUNT(*) AS logs,"
            " COALESCE(SUM(litres_millilitres), 0) AS millilitres,"
            " COALESCE(SUM(cost_cents), 0) AS cost_cents FROM fuel_logs"
            " WHERE (? IS NULL OR logged_on >= ?) AND (? IS NULL OR logged_on <= ?)",
            (start, start, end, end),
        )
        by_vehicle = fetch_all(
            conn,
            "SELECT v.registration, COUNT(*) AS logs,"
            " SUM(f.litres_millilitres) AS millilitres"
            " FROM fuel_logs f JOIN vehicles v ON v.id = f.vehicle_id"
            " WHERE (? IS NULL OR f.logged_on >= ?) AND (? IS NULL OR f.logged_on <= ?)"
            " GROUP BY v.registration ORDER BY millilitres DESC, v.registration",
            (start, start, end, end),
        )
        distance = fetch_one(
            conn,
            "SELECT COUNT(*) AS deliveries,"
            " COALESCE(SUM(distance_metres), 0) AS metres FROM deliveries"
            " WHERE status = 'delivered'"
            " AND (? IS NULL OR scheduled_date >= ?) AND (? IS NULL OR scheduled_date <= ?)",
            (start, start, end, end),
        )
    assert fuel is not None and distance is not None
    millilitres = int(fuel["millilitres"])

    def co2_grams(ml: int) -> int:
        return round_half_up(Fraction(ml * factor, 1000))

    return {
        "from_date": start,
        "to_date": end,
        "estimate": True,
        "basis": (
            "logged fuel litres x diesel factor; excludes embodied "
            "carbon, electricity and non-diesel fuels"
        ),
        "diesel_co2_grams_per_litre": factor,
        "fuel_logs": int(fuel["logs"]),
        "fuel_millilitres": millilitres,
        "fuel_cost_cents": int(fuel["cost_cents"]),
        "estimated_co2_grams": co2_grams(millilitres),
        "by_vehicle": [
            {**row, "estimated_co2_grams": co2_grams(int(row["millilitres"]))} for row in by_vehicle
        ],
        "deliveries_completed": int(distance["deliveries"]),
        "delivery_distance_metres": int(distance["metres"]),
    }
