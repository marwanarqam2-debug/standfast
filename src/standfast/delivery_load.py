"""Load planning: will it fit on the vehicle, and if not, by how much?

Component weights are whole grams, vehicle payload whole kilograms, so
the comparison is exact integer arithmetic: a load at exactly payload
fits, one gram over does not, and the excess is reported to the gram.
Two honest unknowns are surfaced rather than assumed away: a vehicle
with no recorded payload (0 kg) cannot be verified, and components
with no recorded weight (0 g) make any "fits" answer provisional --
both are flagged on the result.
"""

from __future__ import annotations

from collections.abc import Sequence

from standfast.deliveries import delivery_row
from standfast.errors import NotFoundError
from standfast.store import Database, Row, fetch_one

GRAMS_PER_KG = 1000


def assess_load(
    lines: Sequence[Row], *, payload_kg: int | None, quantity_key: str = "quantity"
) -> Row:
    """Assess line weights against a payload.

    ``quantity_key`` selects planned, loaded or delivered quantities.
    Returns total weight, excess over payload (0 when it fits or the
    payload is unknown), whether it fits (``None`` when the payload
    is unrecorded), and the SKUs whose weight is unrecorded.
    """
    total_weight = sum(int(line["weight_grams"]) * int(line[quantity_key]) for line in lines)
    unknown = [
        str(line["sku"])
        for line in lines
        if int(line["weight_grams"]) == 0 and int(line[quantity_key]) > 0
    ]
    if payload_kg is None or payload_kg == 0:
        return {
            "total_weight_grams": total_weight,
            "payload_kg": payload_kg,
            "payload_grams": None,
            "excess_grams": 0,
            "fits": None,
            "payload_recorded": False,
            "unknown_weight_skus": unknown,
            "weights_complete": not unknown,
        }
    payload_grams = payload_kg * GRAMS_PER_KG
    excess = max(0, total_weight - payload_grams)
    return {
        "total_weight_grams": total_weight,
        "payload_kg": payload_kg,
        "payload_grams": payload_grams,
        "excess_grams": excess,
        "fits": excess == 0,
        "payload_recorded": True,
        "unknown_weight_skus": unknown,
        "weights_complete": not unknown,
    }


def load_plan(db: Database, *, delivery_id: int, vehicle_id: int | None = None) -> Row:
    """Plan the load for a delivery against its (or a given) vehicle.

    Planning never refuses an overload -- it reports it, with the exact
    excess and a multi-trip split suggestion, so the planner can
    reassign a bigger vehicle or split the trip before anyone loads
    anything. Loading is where overload is refused.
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
    assessment = assess_load(delivery["lines"], payload_kg=payload_kg)
    return {
        "delivery_id": delivery_id,
        "reference": delivery["reference"],
        "kind": delivery["kind"],
        "status": delivery["status"],
        "vehicle_id": int(vehicle["id"]) if vehicle is not None else None,
        "vehicle_registration": vehicle["registration"] if vehicle is not None else None,
        "vehicle_volume_litres": int(vehicle["volume_litres"]) if vehicle is not None else None,
        "total_quantity": delivery["total_quantity"],
        **assessment,
        "split_suggestion": suggest_trips(delivery["lines"], payload_kg=payload_kg),
        "lines": [
            {
                "sku": line["sku"],
                "quantity": line["quantity"],
                "weight_grams": line["weight_grams"],
                "line_weight_grams": line["line_weight_grams"],
            }
            for line in delivery["lines"]
        ],
    }


MAX_SUGGESTED_TRIPS = 500


def suggest_trips(lines: Sequence[Row], *, payload_kg: int | None) -> Row:
    """Split a load into trips that each fit the payload.

    First-fit decreasing by unit weight (heaviest components placed
    first, SKU order breaking ties), splitting line quantities across
    trips as needed. It is a suggestion for the planner, not a
    booking: each trip still needs its own delivery, vehicle slot and
    driver. A single unit heavier than the payload can never travel
    on this vehicle and is named in ``impossible_skus``; components
    with unrecorded weight ride in the first trip and are flagged,
    since their true weight is unknown.
    """
    if payload_kg is None or payload_kg == 0:
        return {
            "trips": [],
            "trips_needed": None,
            "impossible_skus": [],
            "unknown_weight_skus": [
                str(line["sku"]) for line in lines if int(line["weight_grams"]) == 0
            ],
            "reason": "vehicle payload is not recorded",
        }
    payload_grams = payload_kg * GRAMS_PER_KG
    impossible = [str(line["sku"]) for line in lines if int(line["weight_grams"]) > payload_grams]
    unknown = [str(line["sku"]) for line in lines if int(line["weight_grams"]) == 0]
    total_weight = sum(int(line["weight_grams"]) * int(line["quantity"]) for line in lines)
    if total_weight > payload_grams * MAX_SUGGESTED_TRIPS:
        return {
            "trips": [],
            "trips_needed": None,
            "impossible_skus": impossible,
            "unknown_weight_skus": unknown,
            "reason": f"load needs more than {MAX_SUGGESTED_TRIPS} trips on this vehicle",
        }
    ordered = sorted(lines, key=lambda line: (-int(line["weight_grams"]), str(line["sku"])))
    trips: list[Row] = []

    def new_trip() -> Row:
        trip: Row = {"lines": [], "total_quantity": 0, "total_weight_grams": 0}
        trips.append(trip)
        return trip

    for line in ordered:
        unit_weight = int(line["weight_grams"])
        remaining = int(line["quantity"])
        if unit_weight > payload_grams:
            continue  # impossible on this vehicle; named above
        if unit_weight == 0:
            trip = trips[0] if trips else new_trip()
            trip["lines"].append({"sku": line["sku"], "quantity": remaining})
            trip["total_quantity"] += remaining
            continue
        for trip in trips:
            if remaining == 0:
                break
            space = payload_grams - int(trip["total_weight_grams"])
            take = min(remaining, space // unit_weight)
            if take > 0:
                trip["lines"].append({"sku": line["sku"], "quantity": take})
                trip["total_quantity"] += take
                trip["total_weight_grams"] += take * unit_weight
                remaining -= take
        per_trip = payload_grams // unit_weight
        while remaining > 0:
            take = min(remaining, per_trip)
            trip = new_trip()
            trip["lines"].append({"sku": line["sku"], "quantity": take})
            trip["total_quantity"] += take
            trip["total_weight_grams"] += take * unit_weight
            remaining -= take
    for index, trip in enumerate(trips, start=1):
        trip["trip"] = index
    return {
        "trips": trips,
        "trips_needed": len(trips) if not impossible else None,
        "impossible_skus": impossible,
        "unknown_weight_skus": unknown,
        "reason": None,
    }
