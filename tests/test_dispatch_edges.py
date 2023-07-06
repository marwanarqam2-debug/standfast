"""Dispatch edge cases: validation, states, missed windows."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_dispatch import DAY, seed

from standfast.catalogue import create_site
from standfast.deliveries import plan_delivery
from standfast.dispatch import confirm_route, list_routes, plan_route, set_grid
from standfast.dispatch_optimise import optimise_assignments
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.fuel import fuel_report, list_fuel_logs, log_fuel
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.store import Database
from standfast.workforce import create_vehicle


def test_grid_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        set_grid(db, actor=actor, kind="depot", record_id=1, x_metres=0, y_metres=0)
    with pytest.raises(ValidationError):
        set_grid(db, actor=actor, kind="yard", record_id=1, x_metres=True, y_metres=0)
    with pytest.raises(NotFoundError):
        set_grid(db, actor=actor, kind="yard", record_id=999, x_metres=0, y_metres=0)


def test_plan_route_validation(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    base = {"plan_date": DAY, "yard_id": ids["yard_id"]}
    with pytest.raises(ValidationError):
        plan_route(db, actor=actor, delivery_ids=[ids["deliveries"][0]] * 2, **base)
    with pytest.raises(NotFoundError):
        plan_route(db, actor=actor, delivery_ids=ids["deliveries"], vehicle_id=999, **base)
    with pytest.raises(NotFoundError):
        plan_route(db, actor=actor, delivery_ids=ids["deliveries"], driver_member_id=999, **base)
    with pytest.raises(NotFoundError):
        plan_route(db, actor=actor, delivery_ids=[999], **base)
    with pytest.raises(ValidationError):
        list_routes(db, status="lost")


def test_plan_route_destination_without_grid(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    site = create_site(db, actor=actor, customer_id=ids["customer_id"], name="No Grid")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=ids["customer_id"],
        site_id=int(site["id"]),
        start_date=DAY,
        expected_end_date=date(2026, 3, 30),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=1)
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
    with pytest.raises(ValidationError) as caught:
        plan_route(
            db,
            actor=actor,
            plan_date=DAY,
            yard_id=ids["yard_id"],
            delivery_ids=[int(delivery["id"])],
        )
    assert caught.value.code == "route_destination_no_grid"
    assert "No Grid" in caught.value.message


def test_confirm_refuses_missed_window(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=ids["vehicle_id"],
        start_time="11:30",
    )
    with pytest.raises(ConflictError) as caught:
        confirm_route(db, actor=actor, route_id=int(route["id"]))
    assert caught.value.code == "route_misses_window"


def test_optimise_validation(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(ValidationError):
        optimise_assignments(
            db, plan_date=DAY, yard_id=ids["yard_id"], delivery_ids=[], vehicle_ids=[1]
        )
    with pytest.raises(ValidationError):
        optimise_assignments(
            db,
            plan_date=DAY,
            yard_id=ids["yard_id"],
            delivery_ids=ids["deliveries"],
            vehicle_ids=[],
        )
    with pytest.raises(NotFoundError):
        optimise_assignments(
            db,
            plan_date=DAY,
            yard_id=ids["yard_id"],
            delivery_ids=ids["deliveries"],
            vehicle_ids=[999],
        )


def test_fuel_validation_and_empty_report(db: Database, actor: str) -> None:
    vehicle = create_vehicle(db, actor=actor, registration="ZZ99 ZZZ", payload_kg=1000)
    assert fuel_report(db, vehicle_id=int(vehicle["id"])) == []
    assert list_fuel_logs(db, vehicle_id=int(vehicle["id"])) == []
    log_fuel(
        db,
        actor=actor,
        vehicle_id=int(vehicle["id"]),
        logged_on=DAY,
        odometer_km=100,
        litres_millilitres=20000,
        cost_cents=3000,
    )
    report = fuel_report(db, vehicle_id=int(vehicle["id"]))
    assert report[0]["consumption"] is None
    with pytest.raises(NotFoundError):
        log_fuel(
            db,
            actor=actor,
            vehicle_id=999,
            logged_on=DAY,
            odometer_km=1,
            litres_millilitres=1000,
            cost_cents=100,
        )
    with pytest.raises(ValidationError):
        log_fuel(
            db,
            actor=actor,
            vehicle_id=int(vehicle["id"]),
            logged_on=DAY,
            odometer_km=-1,
            litres_millilitres=1000,
            cost_cents=100,
        )
    with pytest.raises(ValidationError):
        log_fuel(
            db,
            actor=actor,
            vehicle_id=int(vehicle["id"]),
            logged_on=DAY,
            odometer_km=1,
            litres_millilitres=1000,
            cost_cents=-5,
        )
    assert StateError  # imported for state assertions elsewhere


def test_replan_route(db: Database, actor: str) -> None:
    from standfast.dispatch import get_route, replan_route

    ids = seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_id=ids["vehicle_id"],
    )
    replanned = replan_route(
        db, actor=actor, route_id=int(route["id"]), reason="vehicle swap", start_time="08:00"
    )
    assert replanned["reference"] != route["reference"]
    assert replanned["status"] == "draft"
    assert replanned["start_time"] == "08:00"
    assert get_route(db, int(route["id"]))["status"] == "cancelled"
    with pytest.raises(StateError):
        replan_route(db, actor=actor, route_id=int(route["id"]), reason="again")
