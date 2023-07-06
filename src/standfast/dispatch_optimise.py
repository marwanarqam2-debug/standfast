"""Assignment optimisation, dispatch board and driver hours.

Split from :mod:`standfast.dispatch` at the planning seam: that
module records route plans, this one recommends assignments and
reports the day. The optimiser is exact within its stated bounds.
"""

from __future__ import annotations

from datetime import date

from standfast.dispatch_planning import (
    _destination,
    _driver_cap,
    _load_check,
    _require_delivery_on_date,
    _require_yard_depot,
    _route_estimate,
    get_route,
    list_routes,
)
from standfast.errors import NotFoundError, ValidationError
from standfast.routing import GridPoint
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import parse_time

MAX_OPTIMISE_DELIVERIES = 8
MAX_OPTIMISE_VEHICLES = 4
_UNASSIGNED_PENALTY_METRES = 1_000_000


def optimise_assignments(
    db: Database,
    *,
    plan_date: date,
    yard_id: int,
    delivery_ids: list[int],
    vehicle_ids: list[int],
    start_time: str = "07:00",
) -> Row:
    """Exact best assignment of deliveries to vehicles for one day.

    Searches every assignment (bounded: 8 deliveries, 4 vehicles),
    keeping only load/window/driving-cap feasible routes, and
    minimises total estimated distance with a heavy penalty per
    unassigned delivery. Read-only: it recommends, planning records.
    """
    start_time = parse_time(start_time, field="start time")
    if not delivery_ids or not vehicle_ids:
        raise ValidationError(
            "optimising needs deliveries and vehicles", code="dispatch_optimise_empty"
        )
    if len(delivery_ids) > MAX_OPTIMISE_DELIVERIES:
        raise ValidationError(
            f"exact optimisation is bounded to {MAX_OPTIMISE_DELIVERIES} deliveries;"
            " split the day or plan routes directly",
            code="dispatch_optimise_too_large",
        )
    if len(vehicle_ids) > MAX_OPTIMISE_VEHICLES:
        raise ValidationError(
            f"exact optimisation is bounded to {MAX_OPTIMISE_VEHICLES} vehicles",
            code="dispatch_optimise_too_large",
        )
    with db.read() as conn:
        _yard, depot = _require_yard_depot(conn, yard_id)
        vehicles: list[Row] = []
        for vehicle_id in vehicle_ids:
            vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
            if vehicle is None:
                raise NotFoundError(
                    f"vehicle {vehicle_id} does not exist", code="vehicle_not_found"
                )
            vehicles.append(vehicle)
        stops: dict[int, tuple[Row, str, GridPoint]] = {}
        for delivery_id in delivery_ids:
            delivery = _require_delivery_on_date(conn, delivery_id, plan_date)
            name, point = _destination(conn, delivery)
            if point is None:
                raise ValidationError(
                    f"destination {name!r} has no grid coordinates",
                    code="route_destination_no_grid",
                )
            stops[delivery_id] = (delivery, name, point)
        cap = _driver_cap(db)
        # Feasibility + cost of every (vehicle, subset) pair, cached.
        subset_cost: dict[tuple[int, tuple[int, ...]], Row | None] = {}

        def evaluate(vehicle_index: int, subset: tuple[int, ...]) -> Row | None:
            key = (vehicle_index, subset)
            if key in subset_cost:
                return subset_cost[key]
            vehicle = vehicles[vehicle_index]
            load = _load_check(conn, list(subset), vehicle)
            estimate = _route_estimate(
                db,
                depot=depot,
                stops=[stops[delivery_id] for delivery_id in subset],
                start_time=start_time,
            )
            total_minutes = (
                estimate["estimated_drive_minutes"] + estimate["estimated_service_minutes"]
            )
            feasible = (
                load["fits"] is not False
                and not estimate["missed_windows"]
                and total_minutes <= cap
            )
            result = (
                {
                    "vehicle_id": int(vehicle["id"]),
                    "vehicle_registration": vehicle["registration"],
                    "delivery_ids": [leg["delivery_id"] for leg in estimate["legs"]],
                    "legs": estimate["legs"],
                    "total_distance_metres": estimate["total_distance_metres"],
                    "estimated_total_minutes": total_minutes,
                    "load": load,
                }
                if feasible
                else None
            )
            subset_cost[key] = result
            return result

        best: tuple[int, tuple[tuple[int, ...], ...]] | None = None
        # Assign each delivery to a vehicle index or leave unassigned,
        # via recursion over deliveries with subset accumulation.
        assignment: list[list[int]] = [[] for _ in vehicles]

        def search(position: int) -> None:
            nonlocal best
            if position == len(delivery_ids):
                subsets = tuple(tuple(sorted(group)) for group in assignment)
                cost = 0
                assigned = 0
                for index, subset in enumerate(subsets):
                    if not subset:
                        continue
                    evaluated = evaluate(index, subset)
                    if evaluated is None:
                        return
                    cost += int(evaluated["total_distance_metres"])
                    assigned += len(subset)
                cost += _UNASSIGNED_PENALTY_METRES * (len(delivery_ids) - assigned)
                if best is None or cost < best[0]:
                    best = (cost, subsets)
                return
            delivery_id = delivery_ids[position]
            for index in range(len(vehicles)):
                assignment[index].append(delivery_id)
                search(position + 1)
                assignment[index].pop()
            search(position + 1)  # leave unassigned

        search(0)
    assert best is not None
    _, subsets = best
    routes: list[Row] = []
    assigned_ids: set[int] = set()
    with db.read() as conn:
        for index, subset in enumerate(subsets):
            if not subset:
                continue
            evaluated = evaluate(index, subset)
            assert evaluated is not None
            routes.append(evaluated)
            assigned_ids.update(subset)
    return {
        "plan_date": plan_date.isoformat(),
        "yard_id": yard_id,
        "start_time": start_time,
        "routes": routes,
        "unassigned_delivery_ids": [d for d in delivery_ids if d not in assigned_ids],
        "total_distance_metres": sum(int(route["total_distance_metres"]) for route in routes),
        "distance_estimate_note": ("straight-line grid estimate for sequencing, not road distance"),
    }


def dispatch_board(db: Database, *, on_date: date) -> Row:
    """Routes for a date plus deliveries not yet routed."""
    routes = [get_route(db, int(row["id"])) for row in list_routes(db, plan_date=on_date)]
    with db.read() as conn:
        unrouted = fetch_all(
            conn,
            "SELECT d.id, d.reference, d.kind, d.status, d.window_start, d.window_end,"
            " v.registration AS vehicle_registration, m.name AS driver_name"
            " FROM deliveries d LEFT JOIN vehicles v ON v.id = d.vehicle_id"
            " LEFT JOIN crew_members m ON m.id = d.driver_member_id"
            " WHERE d.scheduled_date = ? AND d.status IN ('planned', 'loaded')"
            " AND NOT EXISTS (SELECT 1 FROM route_stops s WHERE s.delivery_id = d.id)"
            " ORDER BY d.window_start, d.id",
            (on_date.isoformat(),),
        )
    return {
        "date": on_date.isoformat(),
        "routes": routes,
        "unrouted_deliveries": unrouted,
        "counts": {"routes": len(routes), "unrouted_deliveries": len(unrouted)},
    }


def driver_hours_report(db: Database, *, on_date: date) -> list[Row]:
    """Driving-plus-service minutes per driver from confirmed routes."""
    cap = _driver_cap(db)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT m.id AS member_id, m.name AS driver_name,"
            " COUNT(r.id) AS routes,"
            " COALESCE(SUM(r.estimated_drive_minutes), 0) AS drive_minutes,"
            " COALESCE(SUM(r.estimated_service_minutes), 0) AS service_minutes"
            " FROM route_plans r JOIN crew_members m ON m.id = r.driver_member_id"
            " WHERE r.plan_date = ? AND r.status IN ('confirmed', 'completed')"
            " GROUP BY m.id ORDER BY m.name",
            (on_date.isoformat(),),
        )
    for row in rows:
        total = int(row["drive_minutes"]) + int(row["service_minutes"])
        row["total_minutes"] = total
        row["daily_driving_cap_minutes"] = cap
        row["within_cap"] = total <= cap
        row["remaining_minutes"] = cap - total
    return rows
