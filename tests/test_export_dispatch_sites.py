"""Export entities and metrics for dispatch/site operations."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_customer, create_site
from standfast.data_export import export_json
from standfast.fuel import log_fuel
from standfast.site_ops import record_induction
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, create_vehicle


def test_export_and_metrics_sections(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Tower A")
    crew = create_crew(db, actor=actor, name="Alpha")
    crew = add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Jo")
    member_id = int(crew["members"][0]["id"])
    record_induction(
        db,
        actor=actor,
        site_id=int(site["id"]),
        member_id=member_id,
        inducted_on=date(2026, 1, 5),
        expires_on=date(2026, 7, 5),
        inducted_by="Manager",
    )
    vehicle = create_vehicle(db, actor=actor, registration="AB12", payload_kg=1000)
    log_fuel(
        db,
        actor=actor,
        vehicle_id=int(vehicle["id"]),
        logged_on=date(2026, 3, 2),
        odometer_km=1000,
        litres_millilitres=40_000,
        cost_cents=6000,
        full_tank=True,
    )
    exported = export_json(db, actor=actor)
    entities = exported["entities"]
    assert entities["site_inductions"][0]["member_id"] == member_id
    assert entities["fuel_logs"][0]["litres_millilitres"] == 40_000
    assert "route_plans" in entities
    assert "snags" in entities
    metrics = collect_metrics(db, as_of=date(2026, 3, 2))
    assert metrics["dispatch"]["fuel_cost_cents"] == 6000
    assert metrics["sites"]["inductions_valid"] == 1
