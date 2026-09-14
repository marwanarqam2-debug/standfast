"""Export includes testing, fleet and requests entities."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.data_export import export_json
from standfast.fleet import record_inspection, record_licence
from standfast.requests import create_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.workforce import create_crew, create_vehicle


def test_export_testing_entities(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    regime = create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=10,
        quantity_failed=2,
        tester="pat",
        tested_on=date(2026, 12, 25),
        regime_id=regime["id"],
    )
    envelope = export_json(db, actor=actor)
    assert envelope["counts"]["test_regimes"] == 1
    assert envelope["counts"]["component_tests"] == 1
    exported = envelope["entities"]["component_tests"][0]
    assert exported["quantity_failed"] == 2
    assert exported["reference"].startswith("TEST-")


def test_export_fleet_entities(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=date(2026, 12, 25),
        defects=[("brakes", "critical", "pedal to floor")],
    )
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 173
    assert envelope["counts"]["vehicle_inspections"] == 1
    assert envelope["counts"]["vehicle_defects"] == 1
    assert envelope["counts"]["driver_licences"] == 1
    inspection = envelope["entities"]["vehicle_inspections"][0]
    assert inspection["result"] == "fail"
    assert inspection["defects"][0]["severity"] == "critical"


def test_export_service_requests(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Bent guardrail",
        requested_on=date(2026, 12, 25),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 173
    assert envelope["counts"]["service_requests"] == 1
    exported = envelope["entities"]["service_requests"][0]
    assert exported["reference"] == "REQ-000001"
    assert exported["sla_due_on"] == "2026-12-28"
