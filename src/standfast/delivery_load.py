"""Load planning: will it fit on the vehicle, and if not, by how much?

Two constraints, both exact integer arithmetic: payload (component
weights in grams against vehicle payload in kilograms) and volume
(component litres against vehicle volume in litres). A load exactly
at either limit fits; one gram or one litre over does not, and the
excess is reported exactly.

Honest unknowns are surfaced, never assumed away: an unrecorded
vehicle payload or volume (0) cannot be verified for that
constraint, and components with unrecorded weight or volume (0) make
any "fits" answer provisional -- all flagged on the result. The
overall ``fits`` is False if any recorded constraint fails, True if
every recorded constraint passes, and None when neither capacity is
recorded.
"""

from __future__ import annotations

from collections.abc import Sequence

from standfast.deliveries import delivery_row
from standfast.errors import NotFoundError
from standfast.store import Database, Row, fetch_one

GRAMS_PER_KG = 1000
MAX_SUGGESTED_TRIPS = 500


def assess_load(
    lines: Sequence[Row],
    *,
    payload_kg: int | None,
    volume_litres: int | None = None,
    quantity_key: str = "quantity",
) -> Row:
    """Assess line weights and volumes against vehicle capacities."""
    total_weight = sum(int(line["weight_grams"]) * int(line[quantity_key]) for line in lines)
    total_volume = sum(
        int(line.get("volume_litres", 0)) * int(line[quantity_key]) for line in lines
    )
    unknown_weight = [
        str(line["sku"])
        for line in lines
        if int(line["weight_grams"]) == 0 and int(line[quantity_key]) > 0
    ]
    unknown_volume = [
        str(line["sku"])
        for line in lines
        if int(line.get("volume_litres", 0)) == 0 and int(line[quantity_key]) > 0
    ]
    payload_recorded = payload_kg is not None and payload_kg > 0
    volume_recorded = volume_litres is not None and volume_litres > 0
    payload_grams = payload_kg * GRAMS_PER_KG if payload_kg is not None and payload_kg > 0 else None
    excess_grams = max(0, total_weight - payload_grams) if payload_grams is not None else 0
    excess_litres = (
        max(0, total_volume - volume_litres)
        if volume_litres is not None and volume_litres > 0
        else 0
    )
    weight_fits = excess_grams == 0 if payload_recorded else None
    volume_fits = excess_litres == 0 if volume_recorded else None
    recorded = [fits for fits in (weight_fits, volume_fits) if fits is not None]
    fits = all(recorded) if recorded else None
    return {
        "total_weight_grams": total_weight,
        "payload_kg": payload_kg,
        "payload_grams": payload_grams,
        "excess_grams": excess_grams,
        "weight_fits": weight_fits,
        "payload_recorded": payload_recorded,
        "unknown_weight_skus": unknown_weight,
        "weights_complete": not unknown_weight,
        "total_volume_litres": total_volume,
        "vehicle_volume_litres": volume_litres,
        "excess_litres": excess_litres,
        "volume_fits": volume_fits,
        "volume_recorded": volume_recorded,
        "unknown_volume_skus": unknown_volume,
        "volumes_complete": not unknown_volume,
        "fits": fits,
    }


def load_plan(db: Database, *, delivery_id: int, vehicle_id: int | None = None) -> Row:
    """Plan the load for a delivery against its (or a given) vehicle.

    Planning never refuses an overload -- it reports it, with exact
    excesses and a multi-trip split suggestion. Loading is where
    overload is refused.
    """
    with db.read() as conn:
        delivery = delivery_row(conn, delivery_id)
        vehicle: Row | None = None
        chosen_vehicle_id = vehicle_id if vehicle_id is not None else delivery["vehicle_id"]
        if chosen_vehicle_id is not None:
            vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (chosen_vehicle_id,))
            if vehicle is None:
                raise NotFoundError(
                    f"vehicle {chosen_vehicle_id} does not exist", code="vehicle_not_found"
                )
    payload_kg = int(vehicle["payload_kg"]) if vehicle is not None else None
    volume_litres = int(vehicle["volume_litres"]) if vehicle is not None else None
    assessment = assess_load(delivery["lines"], payload_kg=payload_kg, volume_litres=volume_litres)
    return {
        "delivery_id": delivery_id,
        "reference": delivery["reference"],
        "kind": delivery["kind"],
        "status": delivery["status"],
        "vehicle_id": int(vehicle["id"]) if vehicle is not None else None,
        "vehicle_registration": vehicle["registration"] if vehicle is not None else None,
        "total_quantity": delivery["total_quantity"],
        **assessment,
        "split_suggestion": suggest_trips(
            delivery["lines"], payload_kg=payload_kg, volume_litres=volume_litres
        ),
        "lines": [
            {
                "sku": line["sku"],
                "quantity": line["quantity"],
                "weight_grams": line["weight_grams"],
                "line_weight_grams": line["line_weight_grams"],
                "volume_litres": line["volume_litres"],
                "line_volume_litres": line["line_volume_litres"],
            }
            for line in delivery["lines"]
        ],
    }


def suggest_trips(
    lines: Sequence[Row],
    *,
    payload_kg: int | None,
    volume_litres: int | None = None,
) -> Row:
    """Split a load into trips fitting both recorded capacities.

    First-fit decreasing by unit weight (SKU breaking ties), splitting
    line quantities across trips; each placement respects whichever
    capacities are recorded. A single unit exceeding a recorded
    capacity can never travel on this vehicle and is named in
    ``impossible_skus``; components with unrecorded weight and volume
    ride in the first trip and are flagged.
    """
    payload_grams = payload_kg * GRAMS_PER_KG if payload_kg is not None and payload_kg > 0 else None
    volume_capacity = volume_litres if volume_litres is not None and volume_litres > 0 else None
    unknown_weight = [str(line["sku"]) for line in lines if int(line["weight_grams"]) == 0]
    unknown_volume = [str(line["sku"]) for line in lines if int(line.get("volume_litres", 0)) == 0]
    if payload_grams is None and volume_capacity is None:
        return {
            "trips": [],
            "trips_needed": None,
            "impossible_skus": [],
            "unknown_weight_skus": unknown_weight,
            "unknown_volume_skus": unknown_volume,
            "reason": "vehicle payload is not recorded",
        }
    impossible = [
        str(line["sku"])
        for line in lines
        if (payload_grams is not None and int(line["weight_grams"]) > payload_grams)
        or (volume_capacity is not None and int(line.get("volume_litres", 0)) > volume_capacity)
    ]
    total_weight = sum(int(line["weight_grams"]) * int(line["quantity"]) for line in lines)
    total_volume = sum(int(line.get("volume_litres", 0)) * int(line["quantity"]) for line in lines)
    if (payload_grams is not None and total_weight > payload_grams * MAX_SUGGESTED_TRIPS) or (
        volume_capacity is not None and total_volume > volume_capacity * MAX_SUGGESTED_TRIPS
    ):
        return {
            "trips": [],
            "trips_needed": None,
            "impossible_skus": impossible,
            "unknown_weight_skus": unknown_weight,
            "unknown_volume_skus": unknown_volume,
            "reason": f"load needs more than {MAX_SUGGESTED_TRIPS} trips on this vehicle",
        }
    ordered = sorted(lines, key=lambda line: (-int(line["weight_grams"]), str(line["sku"])))
    trips: list[Row] = []

    def new_trip() -> Row:
        trip: Row = {
            "lines": [],
            "total_quantity": 0,
            "total_weight_grams": 0,
            "total_volume_litres": 0,
        }
        trips.append(trip)
        return trip

    def capacity_for(trip: Row, unit_weight: int, unit_volume: int) -> int:
        """Units of this line that still fit on ``trip``."""
        limits: list[int] = []
        if payload_grams is not None and unit_weight > 0:
            limits.append((payload_grams - int(trip["total_weight_grams"])) // unit_weight)
        if volume_capacity is not None and unit_volume > 0:
            limits.append((volume_capacity - int(trip["total_volume_litres"])) // unit_volume)
        return min(limits) if limits else 0

    def place(trip: Row, line: Row, take: int) -> None:
        trip["lines"].append({"sku": line["sku"], "quantity": take})
        trip["total_quantity"] += take
        trip["total_weight_grams"] += take * int(line["weight_grams"])
        trip["total_volume_litres"] += take * int(line.get("volume_litres", 0))

    for line in ordered:
        unit_weight = int(line["weight_grams"])
        unit_volume = int(line.get("volume_litres", 0))
        remaining = int(line["quantity"])
        if str(line["sku"]) in impossible:
            continue
        constrained = (payload_grams is not None and unit_weight > 0) or (
            volume_capacity is not None and unit_volume > 0
        )
        if not constrained:
            # Unknown in every recorded dimension: rides first, flagged.
            place(trips[0] if trips else new_trip(), line, remaining)
            continue
        for trip in trips:
            if remaining == 0:
                break
            take = min(remaining, capacity_for(trip, unit_weight, unit_volume))
            if take > 0:
                place(trip, line, take)
                remaining -= take
        while remaining > 0:
            trip = new_trip()
            take = min(remaining, capacity_for(trip, unit_weight, unit_volume))
            assert take > 0  # not impossible, so a fresh trip fits at least one
            place(trip, line, take)
            remaining -= take
    for index, trip in enumerate(trips, start=1):
        trip["trip"] = index
    return {
        "trips": trips,
        "trips_needed": len(trips) if not impossible else None,
        "impossible_skus": impossible,
        "unknown_weight_skus": unknown_weight,
        "unknown_volume_skus": unknown_volume,
        "reason": None,
    }
