"""Delivery lifecycle: load, unload, dispatch, complete, fail, cancel."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_deliveries import plan, seed_hire

from standfast.delivery_lifecycle import load_delivery
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle


def seed_delivery(db: Database, actor: str, *, payload_kg: int = 3500) -> tuple[int, int, int]:
    """Planned delivery with vehicle and driver; returns their ids."""
    hire_id = seed_hire(db, actor)
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=payload_kg)
    delivery = plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=int(vehicle["id"]),
        driver_member_id=int(crew["members"][0]["id"]),
    )
    return int(delivery["id"]), int(vehicle["id"]), int(crew["members"][0]["id"])


def test_load_full_delivery(db: Database, actor: str) -> None:
    delivery_id, _, _ = seed_delivery(db, actor)
    loaded = load_delivery(db, actor=actor, delivery_id=delivery_id)
    assert loaded["status"] == "loaded"
    assert loaded["loaded_at"] is not None
    assert loaded["total_loaded_quantity"] == 70
    assert loaded["loaded_weight_grams"] == 800000
    with pytest.raises(StateError) as excinfo:
        load_delivery(db, actor=actor, delivery_id=delivery_id)
    assert excinfo.value.code == "delivery_transition_invalid"


def test_load_part_load_and_validation(db: Database, actor: str) -> None:
    delivery_id, _, _ = seed_delivery(db, actor)
    loaded = load_delivery(
        db, actor=actor, delivery_id=delivery_id, loaded_lines=[("BOARD-225", 10)]
    )
    assert loaded["total_loaded_quantity"] == 10  # unlisted lines load zero
    assert loaded["loaded_weight_grams"] == 120000

    delivery_id2, _, _ = seed_delivery_second(db, actor)
    with pytest.raises(ConflictError) as excinfo:
        load_delivery(db, actor=actor, delivery_id=delivery_id2, loaded_lines=[("BOARD-225", 51)])
    assert excinfo.value.code == "delivery_quantity_exceeds_line"
    with pytest.raises(ValidationError):
        load_delivery(db, actor=actor, delivery_id=delivery_id2, loaded_lines=[("COUPLER-01", 1)])
    with pytest.raises(ValidationError):
        load_delivery(db, actor=actor, delivery_id=delivery_id2, loaded_lines=[])
    with pytest.raises(ValidationError):
        load_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id2,
            loaded_lines=[("BOARD-225", 1), ("BOARD-225", 1)],
        )


def seed_delivery_second(db: Database, actor: str) -> tuple[int, int, int]:
    from tests.test_deliveries import seed_hire_reserved_only

    hire_id = seed_hire_reserved_only(db, actor)
    delivery = plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=1,
        driver_member_id=1,
        scheduled_date=date(2026, 1, 6),
    )
    return int(delivery["id"]), 1, 1


def test_load_refuses_overload_with_exact_excess(db: Database, actor: str) -> None:
    delivery_id, _, _ = seed_delivery(db, actor, payload_kg=799)
    with pytest.raises(ConflictError) as excinfo:
        load_delivery(db, actor=actor, delivery_id=delivery_id)
    assert excinfo.value.code == "delivery_overloaded"
    assert "exceeds vehicle SF24 ABC payload 799000 g by 1000 g" in excinfo.value.message
    # A part-load that fits the same vehicle is fine.
    loaded = load_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        loaded_lines=[("BOARD-225", 50), ("TUBE-48-3M", 19)],
    )
    assert loaded["loaded_weight_grams"] == 790000


def test_load_requires_vehicle_with_recorded_payload(db: Database, actor: str) -> None:
    hire_id = seed_hire(db, actor)
    delivery = plan(db, actor, hire_id=hire_id)
    with pytest.raises(ConflictError) as excinfo:
        load_delivery(db, actor=actor, delivery_id=int(delivery["id"]))
    assert excinfo.value.code == "delivery_vehicle_required"
    mystery = create_vehicle(db, actor=actor, registration="SF24 ???")
    with pytest.raises(ConflictError) as excinfo:
        load_delivery(
            db, actor=actor, delivery_id=int(delivery["id"]), vehicle_id=int(mystery["id"])
        )
    assert excinfo.value.code == "vehicle_payload_unknown"
    # Assigning a proper vehicle at load time works.
    proper = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    loaded = load_delivery(
        db, actor=actor, delivery_id=int(delivery["id"]), vehicle_id=int(proper["id"])
    )
    assert loaded["vehicle_registration"] == "SF24 ABC"


def test_unload_and_reload(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import unload_delivery

    delivery_id, _, _ = seed_delivery(db, actor)
    with pytest.raises(StateError):
        unload_delivery(db, actor=actor, delivery_id=delivery_id)  # still planned
    load_delivery(db, actor=actor, delivery_id=delivery_id)
    unloaded = unload_delivery(db, actor=actor, delivery_id=delivery_id)
    assert unloaded["status"] == "planned"
    assert unloaded["total_loaded_quantity"] == 0
    assert unloaded["loaded_at"] is None
    assert unloaded["vehicle_id"] is not None  # assignment stays
    reloaded = load_delivery(
        db, actor=actor, delivery_id=delivery_id, loaded_lines=[("TUBE-48-3M", 20)]
    )
    assert reloaded["total_loaded_quantity"] == 20


def test_dispatch_requires_driver(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import dispatch_delivery

    delivery_id, _, driver_id = seed_delivery(db, actor)
    with pytest.raises(StateError):
        dispatch_delivery(db, actor=actor, delivery_id=delivery_id)  # not loaded yet
    load_delivery(db, actor=actor, delivery_id=delivery_id)
    dispatched = dispatch_delivery(db, actor=actor, delivery_id=delivery_id)
    assert dispatched["status"] == "in_transit"
    assert dispatched["dispatched_at"] is not None
    assert dispatched["driver_member_id"] == driver_id

    # A delivery loaded without a driver cannot dispatch until one is named.
    from tests.test_deliveries import seed_hire_reserved_only

    hire_id = seed_hire_reserved_only(db, actor)
    vehicle = create_vehicle(db, actor=actor, registration="SF24 XYZ", payload_kg=3500)
    second = plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=int(vehicle["id"]),
        scheduled_date=date(2026, 1, 7),
    )
    load_delivery(db, actor=actor, delivery_id=int(second["id"]))
    with pytest.raises(ConflictError) as excinfo:
        dispatch_delivery(db, actor=actor, delivery_id=int(second["id"]))
    assert excinfo.value.code == "delivery_driver_required"
    dispatched = dispatch_delivery(
        db, actor=actor, delivery_id=int(second["id"]), driver_member_id=driver_id
    )
    assert dispatched["status"] == "in_transit"


def _in_transit(db: Database, actor: str) -> int:
    from standfast.delivery_lifecycle import dispatch_delivery

    delivery_id, _, _ = seed_delivery(db, actor)
    load_delivery(db, actor=actor, delivery_id=delivery_id)
    dispatch_delivery(db, actor=actor, delivery_id=delivery_id)
    return delivery_id


def test_complete_with_proof_of_delivery(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery

    delivery_id = _in_transit(db, actor)
    completed = complete_delivery(db, actor=actor, delivery_id=delivery_id, received_by="Jo Mercer")
    assert completed["status"] == "delivered"
    assert completed["received_by"] == "Jo Mercer"
    assert completed["delivered_at"] is not None
    assert completed["total_delivered_quantity"] == 70
    with pytest.raises(StateError):
        complete_delivery(db, actor=actor, delivery_id=delivery_id, received_by="Jo")


def test_complete_short_delivery_condition_notes_and_waiting(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery

    delivery_id = _in_transit(db, actor)
    completed = complete_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        received_by="Jo Mercer",
        delivered_lines=[("BOARD-225", 48), ("TUBE-48-3M", 20)],
        condition_notes=[("BOARD-225", "2 boards refused: split ends")],
        waiting_minutes=46,
        delivered_at="2026-01-05T09:30:00+00:00",
    )
    assert completed["total_delivered_quantity"] == 68
    board = next(line for line in completed["lines"] if line["sku"] == "BOARD-225")
    assert board["delivered_quantity"] == 48
    assert board["condition_notes"] == "2 boards refused: split ends"
    assert completed["delivered_at"] == "2026-01-05T09:30:00+00:00"
    # Waiting repriced from the snapshot tariff: 46 min = 2 blocks.
    assert completed["waiting_minutes"] == 46
    assert completed["waiting_charge_cents"] == 2500
    assert completed["charge_cents"] == 5000 + 2500


def test_complete_validation(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery

    delivery_id, _, _ = seed_delivery(db, actor)
    with pytest.raises(StateError):  # not in transit yet
        complete_delivery(db, actor=actor, delivery_id=delivery_id, received_by="Jo")
    from standfast.delivery_lifecycle import dispatch_delivery

    load_delivery(db, actor=actor, delivery_id=delivery_id)
    dispatch_delivery(db, actor=actor, delivery_id=delivery_id)
    with pytest.raises(ValidationError):
        complete_delivery(db, actor=actor, delivery_id=delivery_id, received_by="  ")
    with pytest.raises(ConflictError):
        complete_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            received_by="Jo",
            delivered_lines=[("BOARD-225", 51)],
        )
    with pytest.raises(ValidationError):
        complete_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            received_by="Jo",
            condition_notes=[("COUPLER-01", "fine")],
        )
    with pytest.raises(ValidationError):
        complete_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            received_by="Jo",
            delivered_at="next Tuesday",
        )
    with pytest.raises(ValidationError):
        complete_delivery(
            db, actor=actor, delivery_id=delivery_id, received_by="Jo", waiting_minutes=-1
        )


def _collection_in_transit(db: Database, actor: str) -> tuple[int, int]:
    from tests.test_deliveries import seed_hire

    from standfast.delivery_lifecycle import dispatch_delivery

    hire_id = seed_hire(db, actor, dispatch=True)
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 ABC", payload_kg=3500)
    delivery = plan(
        db,
        actor,
        kind="collection",
        hire_id=hire_id,
        vehicle_id=int(vehicle["id"]),
        driver_member_id=int(crew["members"][0]["id"]),
    )
    load_delivery(db, actor=actor, delivery_id=int(delivery["id"]))
    dispatch_delivery(db, actor=actor, delivery_id=int(delivery["id"]))
    return int(delivery["id"]), hire_id


def test_collection_completion_records_returns(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery
    from standfast.hires import get_hire

    delivery_id, hire_id = _collection_in_transit(db, actor)
    completed = complete_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        received_by="Yard Gate",
        delivered_lines=[("BOARD-225", 50), ("TUBE-48-3M", 18)],
        damaged_lines=[("BOARD-225", 3)],
        record_returns=True,
    )
    assert completed["status"] == "delivered"
    hire = get_hire(db, hire_id)
    lines = {line["sku"]: line for line in hire["lines"]}
    assert lines["BOARD-225"]["returned_quantity"] == 47
    assert lines["BOARD-225"]["damaged_quantity"] == 3
    assert lines["TUBE-48-3M"]["returned_quantity"] == 18
    assert lines["TUBE-48-3M"]["outstanding"] == 2  # lost/short stays outstanding
    assert hire["status"] == "on_hire"
    assert len(completed["returns"]) == 2


def test_collection_without_flag_records_no_return(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery
    from standfast.hires import get_hire

    delivery_id, hire_id = _collection_in_transit(db, actor)
    complete_delivery(db, actor=actor, delivery_id=delivery_id, received_by="Yard Gate")
    hire = get_hire(db, hire_id)
    assert all(line["returned_quantity"] == 0 for line in hire["lines"])


def test_record_returns_validation(db: Database, actor: str) -> None:
    from standfast.delivery_lifecycle import complete_delivery

    delivery_id = _in_transit(db, actor)  # a delivery, not a collection
    with pytest.raises(ValidationError) as excinfo:
        complete_delivery(
            db, actor=actor, delivery_id=delivery_id, received_by="Jo", record_returns=True
        )
    assert excinfo.value.code == "delivery_returns_kind_invalid"
    with pytest.raises(ValidationError):
        complete_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            received_by="Jo",
            damaged_lines=[("BOARD-225", 1)],
        )


def test_fail_delivery_keeps_charge_and_reason(db: Database, actor: str) -> None:
    from standfast.delivery_amendments import fail_delivery

    delivery_id = _in_transit(db, actor)
    failed = fail_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        reason="Site gate locked, nobody on site",
        waiting_minutes=31,
    )
    assert failed["status"] == "failed"
    assert failed["failed_reason"] == "Site gate locked, nobody on site"
    assert failed["waiting_charge_cents"] == 1250
    assert failed["charge_cents"] == 5000 + 1250
    with pytest.raises(StateError):
        fail_delivery(db, actor=actor, delivery_id=delivery_id, reason="again")


def test_fail_planned_and_reason_required(db: Database, actor: str) -> None:
    from standfast.delivery_amendments import fail_delivery

    delivery_id, _, _ = seed_delivery(db, actor)
    with pytest.raises(ValidationError):
        fail_delivery(db, actor=actor, delivery_id=delivery_id, reason=" ")
    failed = fail_delivery(db, actor=actor, delivery_id=delivery_id, reason="Vehicle breakdown")
    assert failed["status"] == "failed"


def test_cancel_only_planned_and_frees_slot(db: Database, actor: str) -> None:
    from standfast.delivery_amendments import cancel_delivery

    delivery_id, vehicle_id, driver_id = seed_delivery(db, actor)
    cancelled = cancel_delivery(
        db, actor=actor, delivery_id=delivery_id, reason="Customer postponed"
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_reason"] == "Customer postponed"
    # The same vehicle and driver can now be booked in the same window.
    from tests.test_deliveries import seed_hire_reserved_only

    hire_id = seed_hire_reserved_only(db, actor)
    replanned = plan(db, actor, hire_id=hire_id, vehicle_id=vehicle_id, driver_member_id=driver_id)
    assert replanned["status"] == "planned"
    load_delivery(db, actor=actor, delivery_id=int(replanned["id"]))
    with pytest.raises(StateError):
        cancel_delivery(db, actor=actor, delivery_id=int(replanned["id"]), reason="too late")


def test_reschedule_delivery_rechecks_conflicts(db: Database, actor: str) -> None:
    from standfast.delivery_amendments import reschedule_delivery

    delivery_id, vehicle_id, driver_id = seed_delivery(db, actor)
    moved = reschedule_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        scheduled_date=date(2026, 1, 8),
        window_start="13:00",
        window_end="15:00",
    )
    assert moved["scheduled_date"] == "2026-01-08"
    assert moved["window_start"] == "13:00"
    # Book the vehicle on the 9th, then try to move onto it.
    from tests.test_deliveries import seed_hire_reserved_only

    hire_id = seed_hire_reserved_only(db, actor)
    plan(
        db,
        actor,
        hire_id=hire_id,
        vehicle_id=vehicle_id,
        scheduled_date=date(2026, 1, 9),
    )
    with pytest.raises(ConflictError) as excinfo:
        reschedule_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            scheduled_date=date(2026, 1, 9),
            window_start="09:00",
            window_end="11:00",
        )
    assert excinfo.value.code == "vehicle_conflict"
    load_delivery(db, actor=actor, delivery_id=delivery_id)
    with pytest.raises(StateError):
        reschedule_delivery(
            db,
            actor=actor,
            delivery_id=delivery_id,
            scheduled_date=date(2026, 1, 10),
            window_start="08:00",
            window_end="10:00",
        )
    assert driver_id == 1
