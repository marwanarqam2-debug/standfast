"""Dispatch: route planning, assignment optimisation, fuel."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.deliveries import plan_delivery
from standfast.dispatch import (
    cancel_route,
    complete_route,
    confirm_route,
    get_route,
    list_routes,
    plan_route,
    set_grid,
)
from standfast.dispatch_optimise import (
    dispatch_board,
    driver_hours_report,
    optimise_assignments,
)
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.settings import set_setting
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, create_vehicle
from standfast.yards import create_yard

DAY = date(2026, 3, 2)


def seed(db: Database, actor: str) -> dict:
    """Yard at origin, two sites east, one hire+delivery per site."""
    yard = create_yard(db, actor=actor, name="Main Yard")
    set_grid(db, actor=actor, kind="yard", record_id=int(yard["id"]), x_metres=0, y_metres=0)
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=500,
        weight_grams=12_000,
        volume_litres=40,
    )
    vehicle = create_vehicle(
        db, actor=actor, registration="AB12 CDE", payload_kg=3500, volume_litres=8000
    )
    crew = create_crew(db, actor=actor, name="Alpha")
    crew = add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Jo", role="driver")
    driver_id = int(crew["members"][0]["id"])
    deliveries = []
    sites = []
    for index, (x, y) in enumerate(((3000, 0), (6000, 0)), start=1):
        site = create_site(db, actor=actor, customer_id=int(customer["id"]), name=f"Site {index}")
        set_grid(db, actor=actor, kind="site", record_id=int(site["id"]), x_metres=x, y_metres=y)
        hire = create_hire(
            db,
            actor=actor,
            customer_id=int(customer["id"]),
            site_id=int(site["id"]),
            start_date=DAY,
            expected_end_date=date(2026, 3, 30),
        )
        add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=10)
        reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
        delivery = plan_delivery(
            db,
            actor=actor,
            kind="delivery",
            hire_id=int(hire["id"]),
            scheduled_date=DAY,
            window_start="08:00",
            window_end="12:00",
        )
        deliveries.append(int(delivery["id"]))
        sites.append(int(site["id"]))
    return {
        "yard_id": int(yard["id"]),
        "vehicle_id": int(vehicle["id"]),
        "driver_id": driver_id,
        "deliveries": deliveries,
        "sites": sites,
        "customer_id": int(customer["id"]),
    }


def test_route_sequences_nearest_first_and_confirms(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=list(reversed(ids["deliveries"])),
        vehicle_id=ids["vehicle_id"],
        driver_member_id=ids["driver_id"],
    )
    assert route["reference"] == "RTE-000001"
    assert [stop["delivery_id"] for stop in route["stops"]] == ids["deliveries"]
    assert route["total_distance_metres"] == 12_000
    assert route["load"]["fits"] is True
    assert route["within_driving_cap"] is True
    confirmed = confirm_route(db, actor=actor, route_id=int(route["id"]))
    assert confirmed["status"] == "confirmed"
    hours = driver_hours_report(db, on_date=DAY)
    assert hours[0]["driver_name"] == "Jo"
    assert hours[0]["within_cap"] is True
    completed = complete_route(db, actor=actor, route_id=int(route["id"]))
    assert completed["status"] == "completed"
    with pytest.raises(StateError):
        confirm_route(db, actor=actor, route_id=int(route["id"]))


def test_route_refusals(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(ValidationError):
        plan_route(db, actor=actor, plan_date=DAY, yard_id=ids["yard_id"], delivery_ids=[])
    with pytest.raises(ValidationError):
        plan_route(
            db,
            actor=actor,
            plan_date=date(2026, 3, 3),
            yard_id=ids["yard_id"],
            delivery_ids=ids["deliveries"],
        )
    route = plan_route(
        db, actor=actor, plan_date=DAY, yard_id=ids["yard_id"], delivery_ids=ids["deliveries"]
    )
    with pytest.raises(ConflictError):
        plan_route(
            db,
            actor=actor,
            plan_date=DAY,
            yard_id=ids["yard_id"],
            delivery_ids=[ids["deliveries"][0]],
        )
    cancelled = cancel_route(db, actor=actor, route_id=int(route["id"]), reason="rain")
    assert cancelled["status"] == "cancelled"
    assert cancelled["stops"] == []
    # Deliveries freed by cancellation can be routed again.
    again = plan_route(
        db, actor=actor, plan_date=DAY, yard_id=ids["yard_id"], delivery_ids=ids["deliveries"]
    )
    assert again["status"] == "draft"
    assert len(list_routes(db, plan_date=DAY)) == 2
    with pytest.raises(NotFoundError):
        get_route(db, 999)


def test_route_missing_grid_named(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    yard2 = create_yard(db, actor=actor, name="No Grid Yard")
    with pytest.raises(ValidationError) as excinfo:
        plan_route(
            db,
            actor=actor,
            plan_date=DAY,
            yard_id=int(yard2["id"]),
            delivery_ids=ids["deliveries"],
        )
    assert excinfo.value.code == "route_depot_no_grid"


def test_confirm_refuses_overload_and_cap(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    small = create_vehicle(db, actor=actor, registration="SM1", payload_kg=100)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=int(small["id"]),
    )
    assert route["load"]["fits"] is False
    with pytest.raises(ConflictError) as excinfo:
        confirm_route(db, actor=actor, route_id=int(route["id"]))
    assert excinfo.value.code == "route_overloaded"
    set_setting(db, actor=actor, key="dispatch.daily_driving_cap_minutes", value=60)
    cancel_route(db, actor=actor, route_id=int(route["id"]), reason="replan")
    route3 = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=ids["vehicle_id"],
    )
    assert route3["within_driving_cap"] is False
    with pytest.raises(ConflictError) as excinfo:
        confirm_route(db, actor=actor, route_id=int(route3["id"]))
    assert excinfo.value.code == "route_over_driving_cap"


def test_optimise_assignments_exact(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    other = create_vehicle(
        db, actor=actor, registration="XY99", payload_kg=3500, volume_litres=8000
    )
    result = optimise_assignments(
        db,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_ids=[ids["vehicle_id"], int(other["id"])],
    )
    # One vehicle doing both stops (12 km) beats two trips (6 + 12 km).
    assert result["unassigned_delivery_ids"] == []
    assert result["total_distance_metres"] == 12_000
    assert len(result["routes"]) == 1
    with pytest.raises(ValidationError):
        optimise_assignments(
            db,
            plan_date=DAY,
            yard_id=ids["yard_id"],
            delivery_ids=list(range(1, 20)),
            vehicle_ids=[ids["vehicle_id"]],
        )


def test_dispatch_board_unrouted(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    board = dispatch_board(db, on_date=DAY)
    assert board["counts"] == {"routes": 0, "unrouted_deliveries": 2}
    plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=[ids["deliveries"][0]],
    )
    board = dispatch_board(db, on_date=DAY)
    assert board["counts"] == {"routes": 1, "unrouted_deliveries": 1}


def test_confirm_refuses_vehicle_booked_elsewhere(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=ids["vehicle_id"],
    )
    # The route deliveries carry no vehicle until confirmation, so an
    # overlapping trip can still be planned against the vehicle; the
    # confirm step is where the double-booking must be refused.
    plan_delivery(
        db,
        actor=actor,
        kind="delivery",
        hire_id=_hire_for_site(db, ids["sites"][0]),
        scheduled_date=DAY,
        window_start="09:00",
        window_end="11:00",
        vehicle_id=ids["vehicle_id"],
    )
    with pytest.raises(ConflictError) as caught:
        confirm_route(db, actor=actor, route_id=int(route["id"]))
    assert caught.value.code == "vehicle_conflict"


def _hire_for_site(db: Database, site_id: int) -> int:
    with db.read() as conn:
        row = conn.execute(
            "SELECT id FROM hires WHERE site_id = ? ORDER BY id LIMIT 1", (site_id,)
        ).fetchone()
    assert row is not None
    return int(row[0])
