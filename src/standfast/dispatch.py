"""Route lifecycle: reading, confirming, completing, replanning.

Planning lives in :mod:`standfast.dispatch_planning`; this module
owns what happens to a plan afterwards and re-exports the planning
entry points so callers have one import home.
"""

from __future__ import annotations

from datetime import date

from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.dispatch_planning import (
    ROUTE_STATUSES,
    _driver_cap,
    _load_check,
    _route_row,
    get_route,
    list_routes,
    plan_route,
    set_grid,
)
from standfast.errors import ConflictError, StateError
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_text

__all__ = [
    "ROUTE_STATUSES",
    "cancel_route",
    "complete_route",
    "confirm_route",
    "get_route",
    "list_routes",
    "plan_route",
    "replan_route",
    "set_grid",
]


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


def replan_route(
    db: Database,
    *,
    actor: str,
    route_id: int,
    reason: str,
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
    start_time: str | None = None,
) -> Row:
    """Cancel a route and re-sequence its deliveries as a fresh draft.

    The everyday dispatch move when a vehicle drops out or the day
    shifts. Vehicle, driver and start carry over unless overridden.
    Cancellation happens first (freeing the deliveries), so if the
    new plan is refused the old route stays cancelled and the
    deliveries are simply unrouted -- visible on the board, never
    silently half-moved.
    """
    actor = require_actor(actor)
    current = get_route(db, route_id)
    if current["status"] not in ("draft", "confirmed"):
        raise StateError(
            f"route {current['reference']} is {current['status']}; cannot replan",
            code="route_state",
        )
    delivery_ids = [int(stop["delivery_id"]) for stop in current["stops"]]
    cancel_route(db, actor=actor, route_id=route_id, reason=reason)
    return plan_route(
        db,
        actor=actor,
        plan_date=date.fromisoformat(str(current["plan_date"])),
        yard_id=int(current["yard_id"]),
        delivery_ids=delivery_ids,
        vehicle_id=vehicle_id
        if vehicle_id is not None
        else (int(current["vehicle_id"]) if current["vehicle_id"] else None),
        driver_member_id=driver_member_id
        if driver_member_id is not None
        else (int(current["driver_member_id"]) if current["driver_member_id"] else None),
        start_time=start_time or str(current["start_time"]),
    )
