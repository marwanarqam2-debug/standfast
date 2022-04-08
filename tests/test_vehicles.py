"""Vehicle payload/volume and live-delivery status guards."""

from __future__ import annotations

import pytest

from standfast.errors import ConflictError, ValidationError
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle, set_crew_status, set_vehicle_status


def test_payload_defaults_from_capacity_and_vice_versa(db: Database, actor: str) -> None:
    legacy = create_vehicle(db, actor=actor, registration="SF24 AAA", capacity_kg=3500)
    assert legacy["payload_kg"] == 3500
    assert legacy["volume_litres"] == 0
    modern = create_vehicle(
        db, actor=actor, registration="SF24 BBB", payload_kg=7500, volume_litres=18000
    )
    assert modern["capacity_kg"] == 7500
    assert modern["payload_kg"] == 7500
    assert modern["volume_litres"] == 18000
    unrecorded = create_vehicle(db, actor=actor, registration="SF24 CCC")
    assert unrecorded["payload_kg"] == 0  # not recorded; load planning refuses it


def test_payload_capacity_disagreement_and_negatives_refused(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        create_vehicle(db, actor=actor, registration="SF24 AAA", capacity_kg=3500, payload_kg=3000)
    assert excinfo.value.code == "vehicle_capacity_mismatch"
    assert excinfo.value.exit_code == 2
    with pytest.raises(ValidationError):
        create_vehicle(db, actor=actor, registration="SF24 AAA", payload_kg=-1)
    with pytest.raises(ValidationError):
        create_vehicle(db, actor=actor, registration="SF24 AAA", volume_litres=-5)


def _live_delivery(db: Database, *, vehicle_id: int, driver_member_id: int) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, start_date, expected_end_date,"
            " created_by, created_at) VALUES ('SF-000001', 1, '2026-01-05', '2026-02-02',"
            " 'sam', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO deliveries (reference, kind, hire_id, vehicle_id, driver_member_id,"
            " scheduled_date, window_start, window_end, created_by, created_at)"
            " VALUES ('DLV-000001', 'delivery', 1, ?, ?, '2026-01-05', '08:00', '10:00',"
            " 'sam', ?)",
            (vehicle_id, driver_member_id, db.now_iso()),
        )


def test_vehicle_and_crew_cannot_leave_service_with_live_delivery(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    driver_id = int(crew["members"][0]["id"])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", payload_kg=3500)
    _live_delivery(db, vehicle_id=int(vehicle["id"]), driver_member_id=driver_id)
    with pytest.raises(ConflictError) as excinfo:
        set_vehicle_status(db, actor=actor, vehicle_id=int(vehicle["id"]), status="maintenance")
    assert excinfo.value.code == "vehicle_has_live_deliveries"
    with pytest.raises(ConflictError) as excinfo:
        set_crew_status(db, actor=actor, crew_id=int(crew["id"]), status="inactive")
    assert excinfo.value.code == "crew_has_live_deliveries"
