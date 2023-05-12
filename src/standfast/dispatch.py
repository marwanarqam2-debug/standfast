"""Dispatch planning: routes over a day's deliveries.

A route plan sequences deliveries from a yard using grid
coordinates (straight-line estimates, see :mod:`standfast.routing`),
checks the combined load against the vehicle, estimates arrivals
against delivery windows, and totals driving-plus-service minutes
against the daily driving cap setting. Draft plans report problems;
confirming a plan refuses an overloaded vehicle, a missed window or
a driver over the cap -- the yard fixes the plan, the system never
silently relaxes a constraint.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.delivery_load import assess_load
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.routing import (
    GridPoint,
    distance_matrix,
    drive_minutes,
    nearest_neighbour_order,
    tour_distance_metres,
    two_opt_order,
)
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import parse_time, require_actor, require_choice, require_text

ROUTE_STATUSES = ("draft", "confirmed", "completed", "cancelled")


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def set_grid(
    db: Database, *, actor: str, kind: str, record_id: int, x_metres: int, y_metres: int
) -> Row:
    """Record grid coordinates for a site or yard (both or neither)."""
    actor = require_actor(actor)
    table = {"site": "sites", "yard": "yards"}.get(kind)
    if table is None:
        raise ValidationError(f"grid kind must be site or yard, not {kind!r}", code="grid_kind")
    for value, field in ((x_metres, "grid x"), (y_metres, "grid y")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"{field} must be whole metres", code="grid_not_integer")
    with db.transaction() as conn:
        row = fetch_one(conn, f"SELECT * FROM {table} WHERE id = ?", (record_id,))  # noqa: S608
        if row is None:
            raise NotFoundError(f"{kind} {record_id} does not exist", code=f"{kind}_not_found")
        conn.execute(
            f"UPDATE {table} SET grid_x_metres = ?, grid_y_metres = ? WHERE id = ?",  # noqa: S608
            (x_metres, y_metres, record_id),
        )
        db.audit(
            conn,
            actor=actor,
            action=f"{kind}.grid",
            entity_type=kind,
            entity_id=record_id,
            detail={"x_metres": x_metres, "y_metres": y_metres},
        )
        updated = fetch_one(conn, f"SELECT * FROM {table} WHERE id = ?", (record_id,))  # noqa: S608
    assert updated is not None
    return updated


def _destination(conn: sqlite3.Connection, delivery: Row) -> tuple[str, GridPoint | None]:
    """Where a delivery goes: transfer yard, else the hire's site."""
    if delivery["kind"] == "transfer":
        yard = fetch_one(conn, "SELECT * FROM yards WHERE id = ?", (delivery["to_yard_id"],))
        if yard is None:
            return "transfer yard", None
        return str(yard["name"]), _point(yard)
    site = fetch_one(
        conn,
        "SELECT s.* FROM hires h JOIN sites s ON s.id = h.site_id WHERE h.id = ?",
        (delivery["hire_id"],),
    )
    if site is None:
        return "hire site (none recorded)", None
    return str(site["name"]), _point(site)


def _point(row: Row) -> GridPoint | None:
    if row.get("grid_x_metres") is None or row.get("grid_y_metres") is None:
        return None
    return GridPoint(int(row["grid_x_metres"]), int(row["grid_y_metres"]))


def _require_yard_depot(conn: sqlite3.Connection, yard_id: int) -> tuple[Row, GridPoint]:
    yard = fetch_one(conn, "SELECT * FROM yards WHERE id = ?", (yard_id,))
    if yard is None:
        raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
    depot = _point(yard)
    if depot is None:
        raise ValidationError(
            f"yard {yard['name']!r} has no grid coordinates; set them first",
            code="route_depot_no_grid",
        )
    return yard, depot


def _require_delivery_on_date(conn: sqlite3.Connection, delivery_id: int, plan_date: date) -> Row:
    delivery = fetch_one(conn, "SELECT * FROM deliveries WHERE id = ?", (delivery_id,))
    if delivery is None:
        raise NotFoundError(f"delivery {delivery_id} does not exist", code="delivery_not_found")
    if delivery["scheduled_date"] != plan_date.isoformat():
        raise ValidationError(
            f"delivery {delivery['reference']} is scheduled"
            f" {delivery['scheduled_date']}, not {plan_date.isoformat()}",
            code="route_wrong_date",
        )
    return delivery


def _delivery_load_lines(conn: sqlite3.Connection, delivery_ids: list[int]) -> list[Row]:
    if not delivery_ids:
        return []
    marks = ", ".join("?" for _ in delivery_ids)
    return fetch_all(
        conn,
        "SELECT c.sku, c.weight_grams, c.volume_litres,"  # noqa: S608
        " SUM(dl.quantity) AS quantity FROM delivery_lines dl"
        " JOIN components c ON c.id = dl.component_id"
        f" WHERE dl.delivery_id IN ({marks}) GROUP BY c.id ORDER BY c.sku",
        tuple(delivery_ids),
    )


def _route_estimate(
    db: Database,
    *,
    depot: GridPoint,
    stops: list[tuple[Row, str, GridPoint]],
    start_time: str,
) -> Row:
    """Order stops and estimate arrivals against their windows."""
    points = [depot] + [point for _, _, point in stops]
    matrix = distance_matrix(points)
    order = two_opt_order(matrix, nearest_neighbour_order(matrix))
    speed = int(setting_value(db, "dispatch.average_speed_kmh"))
    service = int(setting_value(db, "dispatch.stop_service_minutes"))
    clock = _minutes(start_time)
    previous = 0
    legs: list[Row] = []
    drive_total = 0
    for position, index in enumerate(order, start=1):
        delivery, name, _ = stops[index - 1]
        leg_metres = matrix[previous][index]
        leg_minutes = drive_minutes(leg_metres, average_speed_kmh=speed)
        drive_total += leg_minutes
        arrival = clock + leg_minutes
        window_start = _minutes(str(delivery["window_start"]))
        window_end = _minutes(str(delivery["window_end"]))
        legs.append(
            {
                "delivery_id": int(delivery["id"]),
                "reference": delivery["reference"],
                "destination": name,
                "sequence": position,
                "distance_from_previous_metres": leg_metres,
                "estimated_arrival_time": _clock(arrival),
                "window_start": delivery["window_start"],
                "window_end": delivery["window_end"],
                "arrives_before_window": arrival < window_start,
                "misses_window": arrival > window_end,
            }
        )
        clock = max(arrival, window_start) + service
        previous = index
    return_leg = matrix[previous][0] if order else 0
    return_minutes = drive_minutes(return_leg, average_speed_kmh=speed)
    return {
        "legs": legs,
        "total_distance_metres": tour_distance_metres(matrix, order),
        "estimated_drive_minutes": drive_total + return_minutes,
        "estimated_service_minutes": service * len(order),
        "estimated_return_time": _clock(clock + return_minutes),
        "missed_windows": [leg["reference"] for leg in legs if leg["misses_window"]],
    }


def _load_check(conn: sqlite3.Connection, delivery_ids: list[int], vehicle: Row | None) -> Row:
    lines = _delivery_load_lines(conn, delivery_ids)
    return assess_load(
        lines,
        payload_kg=int(vehicle["payload_kg"]) if vehicle else None,
        volume_litres=int(vehicle["volume_litres"]) if vehicle else None,
    )


def _driver_cap(db: Database) -> int:
    return int(setting_value(db, "dispatch.daily_driving_cap_minutes"))


def plan_route(
    db: Database,
    *,
    actor: str,
    plan_date: date,
    yard_id: int,
    delivery_ids: list[int],
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
    start_time: str = "07:00",
) -> Row:
    """Create a draft route plan sequencing the given deliveries."""
    actor = require_actor(actor)
    start_time = parse_time(start_time, field="start time")
    if not delivery_ids:
        raise ValidationError("a route needs at least one delivery", code="route_empty")
    if len(set(delivery_ids)) != len(delivery_ids):
        raise ValidationError("delivery listed twice on one route", code="route_duplicate")
    with db.transaction() as conn:
        _yard, depot = _require_yard_depot(conn, yard_id)
        vehicle = None
        if vehicle_id is not None:
            vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (vehicle_id,))
            if vehicle is None:
                raise NotFoundError(
                    f"vehicle {vehicle_id} does not exist", code="vehicle_not_found"
                )
            if vehicle["status"] != "active":
                raise StateError(
                    f"vehicle {vehicle['registration']} is {vehicle['status']}",
                    code="vehicle_not_active",
                )
        if driver_member_id is not None:
            driver = fetch_one(conn, "SELECT * FROM crew_members WHERE id = ?", (driver_member_id,))
            if driver is None:
                raise NotFoundError(
                    f"crew member {driver_member_id} does not exist", code="member_not_found"
                )
            if not driver["active"]:
                raise StateError(f"{driver['name']} is inactive", code="member_inactive")
        stops: list[tuple[Row, str, GridPoint]] = []
        for delivery_id in delivery_ids:
            delivery = _require_delivery_on_date(conn, delivery_id, plan_date)
            if delivery["status"] not in ("planned", "loaded"):
                raise StateError(
                    f"delivery {delivery['reference']} is {delivery['status']}",
                    code="route_delivery_state",
                )
            routed = fetch_one(
                conn, "SELECT route_plan_id FROM route_stops WHERE delivery_id = ?", (delivery_id,)
            )
            if routed is not None:
                raise ConflictError(
                    f"delivery {delivery['reference']} is already on route"
                    f" {routed['route_plan_id']}",
                    code="route_delivery_already_routed",
                )
            name, point = _destination(conn, delivery)
            if point is None:
                raise ValidationError(
                    f"destination {name!r} for {delivery['reference']} has no"
                    " grid coordinates; set them first",
                    code="route_destination_no_grid",
                )
            stops.append((delivery, name, point))
        estimate = _route_estimate(db, depot=depot, stops=stops, start_time=start_time)
        cursor = conn.execute(
            "INSERT INTO route_plans (reference, plan_date, yard_id, vehicle_id,"
            " driver_member_id, status, start_time, total_distance_metres,"
            " estimated_drive_minutes, estimated_service_minutes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?)",
            (
                plan_date.isoformat(),
                yard_id,
                vehicle_id,
                driver_member_id,
                start_time,
                estimate["total_distance_metres"],
                estimate["estimated_drive_minutes"],
                estimate["estimated_service_minutes"],
                actor,
                db.now_iso(),
            ),
        )
        route_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "route_plans", route_id, "RTE")
        for leg in estimate["legs"]:
            conn.execute(
                "INSERT INTO route_stops (route_plan_id, delivery_id, sequence,"
                " distance_from_previous_metres, estimated_arrival_time)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    route_id,
                    leg["delivery_id"],
                    leg["sequence"],
                    leg["distance_from_previous_metres"],
                    leg["estimated_arrival_time"],
                ),
            )
        db.audit(
            conn,
            actor=actor,
            action="route.plan",
            entity_type="route_plan",
            entity_id=route_id,
            detail={
                "reference": reference,
                "plan_date": plan_date.isoformat(),
                "deliveries": delivery_ids,
                "total_distance_metres": estimate["total_distance_metres"],
            },
        )
    return get_route(db, route_id)


def _route_row(conn: sqlite3.Connection, route_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT r.*, y.name AS yard_name, v.registration AS vehicle_registration,"
        " m.name AS driver_name FROM route_plans r"
        " JOIN yards y ON y.id = r.yard_id"
        " LEFT JOIN vehicles v ON v.id = r.vehicle_id"
        " LEFT JOIN crew_members m ON m.id = r.driver_member_id WHERE r.id = ?",
        (route_id,),
    )
    if row is None:
        raise NotFoundError(f"route plan {route_id} does not exist", code="route_not_found")
    row["stops"] = fetch_all(
        conn,
        "SELECT s.*, d.reference AS delivery_reference, d.kind, d.status AS delivery_status,"
        " d.window_start, d.window_end FROM route_stops s"
        " JOIN deliveries d ON d.id = s.delivery_id"
        " WHERE s.route_plan_id = ? ORDER BY s.sequence",
        (route_id,),
    )
    return row


def get_route(db: Database, route_id: int) -> Row:
    with db.read() as conn:
        row = _route_row(conn, route_id)
        vehicle = None
        if row["vehicle_id"] is not None:
            vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (row["vehicle_id"],))
        delivery_ids = [int(stop["delivery_id"]) for stop in row["stops"]]
        row["load"] = _load_check(conn, delivery_ids, vehicle)
    total_minutes = int(row["estimated_drive_minutes"]) + int(row["estimated_service_minutes"])
    row["estimated_total_minutes"] = total_minutes
    row["daily_driving_cap_minutes"] = _driver_cap(db)
    row["within_driving_cap"] = total_minutes <= row["daily_driving_cap_minutes"]
    row["distance_estimate_note"] = "straight-line grid estimate for sequencing, not road distance"
    return row


def list_routes(
    db: Database, *, plan_date: date | None = None, status: str | None = None
) -> list[Row]:
    if status is not None:
        status = require_choice(status, ROUTE_STATUSES, field="route status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT r.*, y.name AS yard_name, v.registration AS vehicle_registration,"
            " m.name AS driver_name,"
            " (SELECT COUNT(*) FROM route_stops s WHERE s.route_plan_id = r.id)"
            " AS stop_count FROM route_plans r JOIN yards y ON y.id = r.yard_id"
            " LEFT JOIN vehicles v ON v.id = r.vehicle_id"
            " LEFT JOIN crew_members m ON m.id = r.driver_member_id"
            " WHERE (? IS NULL OR r.plan_date = ?) AND (? IS NULL OR r.status = ?)"
            " ORDER BY r.plan_date, r.id",
            (
                plan_date.isoformat() if plan_date else None,
                plan_date.isoformat() if plan_date else None,
                status,
                status,
            ),
        )
    return rows


def _transition(
    db: Database, *, actor: str, route_id: int, action: str, reason: str | None = None
) -> Row:
    actor = require_actor(actor)
    allowed = {
        "confirm": ("draft", "confirmed"),
        "complete": ("confirmed", "completed"),
        "cancel": (("draft", "confirmed"), "cancelled"),
    }[action]
    sources = allowed[0] if isinstance(allowed[0], tuple) else (allowed[0],)
    target = str(allowed[1])
    if action == "cancel":
        reason = require_text(reason or "", field="cancel reason")
    with db.transaction() as conn:
        row = _route_row(conn, route_id)
        if row["status"] not in sources:
            raise StateError(
                f"route {row['reference']} is {row['status']}; cannot {action}",
                code="route_state",
            )
        if action == "confirm":
            delivery_ids = [int(stop["delivery_id"]) for stop in row["stops"]]
            vehicle = None
            if row["vehicle_id"] is not None:
                vehicle = fetch_one(
                    conn, "SELECT * FROM vehicles WHERE id = ?", (row["vehicle_id"],)
                )
            load = _load_check(conn, delivery_ids, vehicle)
            if load["fits"] is False:
                raise ConflictError(
                    f"combined load exceeds vehicle by {load['excess_grams']} g"
                    f" / {load['excess_litres']} litres",
                    code="route_overloaded",
                )
            missed = [
                str(stop["delivery_reference"])
                for stop in row["stops"]
                if str(stop["estimated_arrival_time"]) > str(stop["window_end"])
            ]
            if missed:
                raise ConflictError(
                    f"estimated arrival misses window for {', '.join(missed)}",
                    code="route_misses_window",
                )
            total = int(row["estimated_drive_minutes"]) + int(row["estimated_service_minutes"])
            cap = _driver_cap(db)
            if total > cap:
                raise ConflictError(
                    f"route needs {total} driving/service minutes, over the daily cap of {cap}",
                    code="route_over_driving_cap",
                )
            # The vehicle/driver must also be free in the diary: every
            # stop is checked against deliveries off this route and
            # against jobs, with route siblings excluded (sharing the
            # vehicle is the point of a route).
            for stop in row["stops"]:
                check_delivery_conflicts(
                    conn,
                    scheduled_date=date.fromisoformat(str(row["plan_date"])),
                    window_start=str(stop["window_start"]),
                    window_end=str(stop["window_end"]),
                    vehicle_id=int(row["vehicle_id"]) if row["vehicle_id"] else None,
                    driver_member_id=(
                        int(row["driver_member_id"]) if row["driver_member_id"] else None
                    ),
                    exclude_delivery_ids=tuple(delivery_ids),
                )
            # Confirming stamps vehicle/driver onto the deliveries so
            # the diary and load checks see the dispatched assignment.
            for delivery_id in delivery_ids:
                conn.execute(
                    "UPDATE deliveries SET vehicle_id = COALESCE(?, vehicle_id),"
                    " driver_member_id = COALESCE(?, driver_member_id) WHERE id = ?",
                    (row["vehicle_id"], row["driver_member_id"], delivery_id),
                )
        if action == "cancel":
            conn.execute("DELETE FROM route_stops WHERE route_plan_id = ?", (route_id,))
            conn.execute(
                "UPDATE route_plans SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
                (reason, route_id),
            )
        else:
            conn.execute("UPDATE route_plans SET status = ? WHERE id = ?", (target, route_id))
        db.audit(
            conn,
            actor=actor,
            action=f"route.{action}",
            entity_type="route_plan",
            entity_id=route_id,
            detail={"from": row["status"], "to": target, "reason": reason},
        )
    return get_route(db, route_id)


def confirm_route(db: Database, *, actor: str, route_id: int) -> Row:
    return _transition(db, actor=actor, route_id=route_id, action="confirm")


def complete_route(db: Database, *, actor: str, route_id: int) -> Row:
    return _transition(db, actor=actor, route_id=route_id, action="complete")


def cancel_route(db: Database, *, actor: str, route_id: int, reason: str) -> Row:
    return _transition(db, actor=actor, route_id=route_id, action="cancel", reason=reason)
