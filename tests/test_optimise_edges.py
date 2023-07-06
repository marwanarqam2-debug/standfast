"""Assignment optimisation: infeasible vehicles leave work unassigned."""

from __future__ import annotations

from tests.test_dispatch import DAY, seed

from standfast.dispatch_optimise import optimise_assignments
from standfast.store import Database
from standfast.workforce import create_vehicle


def test_tiny_vehicle_leaves_deliveries_unassigned(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    tiny = create_vehicle(db, actor=actor, registration="TINY1", payload_kg=1, volume_litres=10)
    result = optimise_assignments(
        db,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_ids=[int(tiny["id"])],
    )
    assert result["routes"] == []
    assert sorted(result["unassigned_delivery_ids"]) == sorted(ids["deliveries"])
    assert result["total_distance_metres"] == 0


def test_mixed_fleet_assigns_only_what_fits(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    tiny = create_vehicle(db, actor=actor, registration="TINY2", payload_kg=1, volume_litres=10)
    result = optimise_assignments(
        db,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
        vehicle_ids=[int(tiny["id"]), ids["vehicle_id"]],
    )
    assert result["unassigned_delivery_ids"] == []
    assert len(result["routes"]) == 1
    assert result["routes"][0]["vehicle_id"] == ids["vehicle_id"]
