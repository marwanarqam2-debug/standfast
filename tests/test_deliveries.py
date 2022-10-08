"""Delivery planning: lines, hire states, transfers and pricing."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.deliveries import get_delivery, plan_delivery
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_returns import return_items
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.jobs import schedule_job
from standfast.store import Database
from standfast.transport_charges import Tariff
from standfast.workforce import create_crew, create_vehicle
from standfast.yards import create_yard

DAY = date(2026, 1, 5)


def seed_hire(db: Database, actor: str, *, dispatch: bool = False) -> int:
    """Reserved (or on-hire) hire: 50 boards at 12 kg, 20 tubes at 10 kg."""
    create_customer(db, actor=actor, name="Acme Builders")
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=200,
        weight_grams=12000,
    )
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=200,
        weight_grams=10000,
    )
    hire = create_hire(
        db, actor=actor, customer_id=1, start_date=DAY, expected_end_date=date(2026, 2, 2)
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=50)
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48-3M", quantity=20)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    if dispatch:
        dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def plan(db: Database, actor: str, **kwargs: object) -> dict:
    kwargs.setdefault("kind", "delivery")
    kwargs.setdefault("scheduled_date", DAY)
    kwargs.setdefault("window_start", "08:00")
    kwargs.setdefault("window_end", "10:00")
    return plan_delivery(db, actor=actor, **kwargs)  # type: ignore[arg-type]


def test_plan_delivery_defaults_lines_from_reserved_hire(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    delivery = plan(db, actor, hire_id=hire_id, distance_metres=12500)
    assert delivery["reference"] == "DLV-000001"
    assert delivery["status"] == "planned"
    assert delivery["hire_reference"] == "SF-000001"
    assert delivery["customer_name"] == "Acme Builders"
    assert [(line["sku"], line["quantity"]) for line in delivery["lines"]] == [
        ("BOARD-225", 50),
        ("TUBE-48-3M", 20),
    ]
    assert delivery["total_quantity"] == 70
    assert delivery["total_weight_grams"] == 50 * 12000 + 20 * 10000
    assert delivery["distance_km"] == "12.500"
    assert delivery["charge_cents"] == 5000 + 1875
    assert get_delivery(db, int(delivery["id"]))["reference"] == "DLV-000001"
    with pytest.raises(NotFoundError):
        get_delivery(db, 999)


def test_plan_delivery_hire_state_rules(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db, actor=actor, customer_id=1, start_date=DAY, expected_end_date=date(2026, 2, 2)
    )
    with pytest.raises(StateError) as excinfo:  # draft hire: nothing promised yet
        plan(db, actor, hire_id=int(hire["id"]))
    assert excinfo.value.code == "delivery_hire_state_invalid"
    with pytest.raises(ValidationError) as excinfo:
        plan(db, actor)  # no hire at all
    assert excinfo.value.code == "delivery_hire_required"
    with pytest.raises(NotFoundError):
        plan(db, actor, hire_id=999)
    with pytest.raises(ValidationError):
        plan(db, actor, kind="teleport", hire_id=int(hire["id"]))


def test_collection_defaults_to_outstanding(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor, dispatch=True)
    return_items(db, actor=actor, hire_id=hire_id, sku="BOARD-225", returned=20)
    delivery = plan(db, actor, kind="collection", hire_id=hire_id)
    assert [(line["sku"], line["quantity"]) for line in delivery["lines"]] == [
        ("BOARD-225", 30),
        ("TUBE-48-3M", 20),
    ]
    # A collection against a merely reserved hire is refused.
    other = seed_hire_reserved_only(db, actor)
    with pytest.raises(StateError):
        plan(db, actor, kind="collection", hire_id=other)


def seed_hire_reserved_only(db: Database, actor: str) -> int:
    hire = create_hire(
        db, actor=actor, customer_id=1, start_date=DAY, expected_end_date=date(2026, 2, 2)
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def test_explicit_lines_validated_against_hire(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    delivery = plan(db, actor, hire_id=hire_id, lines=[("BOARD-225", 10)])
    assert [(line["sku"], line["quantity"]) for line in delivery["lines"]] == [("BOARD-225", 10)]
    with pytest.raises(ConflictError) as excinfo:
        plan(db, actor, hire_id=hire_id, lines=[("BOARD-225", 51)])
    assert excinfo.value.code == "delivery_line_exceeds_hire"
    create_component(
        db, actor=actor, sku="COUPLER-01", name="Coupler", category="coupler", stock_total=10
    )
    with pytest.raises(ValidationError) as excinfo:
        plan(db, actor, hire_id=hire_id, lines=[("COUPLER-01", 1)])
    assert excinfo.value.code == "delivery_line_not_on_hire"
    with pytest.raises(ValidationError) as excinfo:
        plan(db, actor, hire_id=hire_id, lines=[("BOARD-225", 1), ("BOARD-225", 2)])
    assert excinfo.value.code == "delivery_line_duplicate"
    with pytest.raises(ValidationError):
        plan(db, actor, hire_id=hire_id, lines=[("BOARD-225", 0)])
    with pytest.raises(ValidationError) as excinfo:
        plan(db, actor, hire_id=hire_id, lines=[])
    assert excinfo.value.code == "delivery_no_lines"


def test_transfer_between_yards(db: Database, actor: str) -> None:
    seed_hire(db, actor)
    north = create_yard(db, actor=actor, name="North Yard")
    south = create_yard(db, actor=actor, name="South Yard")
    delivery = plan(
        db,
        actor,
        kind="transfer",
        from_yard_id=int(north["id"]),
        to_yard_id=int(south["id"]),
        lines=[("BOARD-225", 25)],
    )
    assert delivery["hire_id"] is None
    assert delivery["from_yard_name"] == "North Yard"
    assert delivery["to_yard_name"] == "South Yard"
    with pytest.raises(ValidationError):
        plan(db, actor, kind="transfer", lines=[("BOARD-225", 1)])  # yards missing
    with pytest.raises(ValidationError):
        plan(
            db,
            actor,
            kind="transfer",
            from_yard_id=int(north["id"]),
            to_yard_id=int(north["id"]),
            lines=[("BOARD-225", 1)],
        )
    with pytest.raises(ValidationError):
        plan(
            db,
            actor,
            kind="transfer",
            hire_id=1,
            from_yard_id=int(north["id"]),
            to_yard_id=int(south["id"]),
            lines=[("BOARD-225", 1)],
        )
    with pytest.raises(ValidationError):
        plan(
            db,
            actor,
            kind="transfer",
            from_yard_id=int(north["id"]),
            to_yard_id=int(south["id"]),
        )  # lines required
    with pytest.raises(NotFoundError):
        plan(
            db,
            actor,
            kind="transfer",
            from_yard_id=int(north["id"]),
            to_yard_id=int(south["id"]),
            lines=[("NOPE-1", 1)],
        )


def test_vehicle_and_driver_assignment_validation(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Dee Driver", "driver"), ("Pat Doyle", "scaffolder")],
    )
    driver_id = next(m["id"] for m in crew["members"] if m["role"] == "driver")
    scaffolder_id = next(m["id"] for m in crew["members"] if m["role"] == "scaffolder")
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    delivery = plan(
        db, actor, hire_id=hire_id, vehicle_id=int(vehicle["id"]), driver_member_id=driver_id
    )
    assert delivery["vehicle_registration"] == "SF24 ABC"
    assert delivery["driver_name"] == "Dee Driver"
    with pytest.raises(ConflictError) as excinfo:
        plan(db, actor, hire_id=hire_id, driver_member_id=scaffolder_id)
    assert excinfo.value.code == "driver_role_invalid"
    with pytest.raises(NotFoundError):
        plan(db, actor, hire_id=hire_id, driver_member_id=999)
    with pytest.raises(NotFoundError):
        plan(db, actor, hire_id=hire_id, vehicle_id=999)


def test_plan_inherits_window_from_job(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 1, 6),
        start_time="09:00",
        end_time="11:00",
        hire_id=hire_id,
    )
    delivery = plan_delivery(db, actor=actor, kind="delivery", job_id=int(job["id"]))
    assert delivery["scheduled_date"] == "2026-01-06"
    assert delivery["window_start"] == "09:00"
    assert delivery["hire_id"] == hire_id
    assert delivery["job_reference"] == job["reference"]
    erect = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=date(2026, 1, 7),
        start_time="08:00",
        end_time="12:00",
        hire_id=hire_id,
    )
    with pytest.raises(ValidationError) as excinfo:
        plan_delivery(db, actor=actor, kind="collection", job_id=int(erect["id"]))
    assert excinfo.value.code == "delivery_job_kind_mismatch"
    with pytest.raises(NotFoundError):
        plan_delivery(db, actor=actor, kind="delivery", job_id=999)
    with pytest.raises(ValidationError) as excinfo:
        plan_delivery(db, actor=actor, kind="delivery", hire_id=hire_id)
    assert excinfo.value.code == "delivery_window_required"


def test_tariff_snapshot_and_waiting_at_plan(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    delivery = plan(
        db,
        actor,
        hire_id=hire_id,
        distance_metres=10000,
        waiting_minutes=46,
        tariff=Tariff(base_cents=4000, per_km_cents=200, waiting_block_cents=1000),
    )
    assert delivery["base_rate_cents"] == 4000
    assert delivery["distance_charge_cents"] == 2000
    assert delivery["waiting_charge_cents"] == 2000
    assert delivery["charge_cents"] == 8000


def _crew_and_vehicle(db: Database, actor: str) -> tuple[int, int]:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    return int(crew["members"][0]["id"]), int(vehicle["id"])


def test_vehicle_and_driver_cannot_double_book_deliveries(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    driver_id, vehicle_id = _crew_and_vehicle(db, actor)
    plan(db, actor, hire_id=hire_id, vehicle_id=vehicle_id, driver_member_id=driver_id)
    with pytest.raises(ConflictError) as excinfo:
        plan(
            db,
            actor,
            hire_id=hire_id,
            vehicle_id=vehicle_id,
            window_start="09:00",
            window_end="11:00",
        )
    assert excinfo.value.code == "vehicle_conflict"
    assert "DLV-000001" in excinfo.value.message
    with pytest.raises(ConflictError) as excinfo:
        plan(
            db,
            actor,
            hire_id=hire_id,
            driver_member_id=driver_id,
            window_start="09:30",
            window_end="10:30",
        )
    assert excinfo.value.code == "driver_conflict"
    # Back-to-back is fine: one window ends exactly when the next starts.
    later = plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=vehicle_id,
        driver_member_id=driver_id,
        window_start="10:00",
        window_end="12:00",
    )
    assert later["window_start"] == "10:00"
    # A different date is fine too.
    plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=vehicle_id,
        scheduled_date=date(2026, 1, 6),
    )


def test_delivery_conflicts_with_job_diary(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    driver_id, vehicle_id = _crew_and_vehicle(db, actor)
    crew_id = 1
    schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="12:00",
        hire_id=hire_id,
        crew_id=crew_id,
    )
    # The driver's crew is erecting; the driver cannot also deliver.
    with pytest.raises(ConflictError) as excinfo:
        plan(db, actor, hire_id=hire_id, driver_member_id=driver_id)
    assert excinfo.value.code == "crew_conflict"
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 1, 6),
        start_time="08:00",
        end_time="10:00",
        hire_id=hire_id,
        vehicle_id=vehicle_id,
    )
    with pytest.raises(ConflictError) as excinfo:
        plan(db, actor, hire_id=hire_id, vehicle_id=vehicle_id, scheduled_date=date(2026, 1, 6))
    assert excinfo.value.code == "vehicle_conflict"


def test_linked_job_is_not_a_self_conflict(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    driver_id, vehicle_id = _crew_and_vehicle(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="10:00",
        hire_id=hire_id,
        crew_id=1,
        vehicle_id=vehicle_id,
    )
    delivery = plan_delivery(
        db,
        actor=actor,
        kind="delivery",
        job_id=int(job["id"]),
        vehicle_id=vehicle_id,
        driver_member_id=driver_id,
    )
    assert delivery["job_id"] == job["id"]


def test_list_deliveries_filters(db: Database, actor: str) -> None:
    from standfast.deliveries import list_deliveries

    hire_id = seed_hire(db, actor)
    driver_id, vehicle_id = _crew_and_vehicle(db, actor)
    plan(db, actor, hire_id=hire_id, vehicle_id=vehicle_id, driver_member_id=driver_id)
    plan(db, actor, hire_id=hire_id, scheduled_date=date(2026, 1, 7))
    rows = list_deliveries(db)
    assert [row["reference"] for row in rows] == ["DLV-000001", "DLV-000002"]
    assert rows[0]["total_quantity"] == 70
    assert rows[0]["total_weight_grams"] == 800000
    assert "lines" not in rows[0]
    assert len(list_deliveries(db, status="planned")) == 2
    assert list_deliveries(db, status="delivered") == []
    assert len(list_deliveries(db, kind="delivery", hire_id=hire_id)) == 2
    assert len(list_deliveries(db, vehicle_id=vehicle_id)) == 1
    assert len(list_deliveries(db, driver_member_id=driver_id)) == 1
    assert len(list_deliveries(db, date_from=date(2026, 1, 6))) == 1
    assert len(list_deliveries(db, date_to=date(2026, 1, 6))) == 1
    with pytest.raises(ValidationError):
        list_deliveries(db, status="teleported")
    with pytest.raises(ValidationError):
        list_deliveries(db, kind="teleport")
    with pytest.raises(ValidationError):
        list_deliveries(db, date_from=date(2026, 1, 7), date_to=date(2026, 1, 6))
