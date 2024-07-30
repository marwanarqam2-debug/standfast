"""Metrics sections for testing, fleet and requests."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_inspection, record_licence
from standfast.requests import create_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def test_testing_metrics_section(db: Database, actor: str) -> None:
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
        tested_on=DAY,
        regime_id=regime["id"],
    )
    metrics = collect_metrics(db, as_of=DAY)
    testing = metrics["testing"]
    assert testing["by_status"] == {"active": 1, "retired": 0}
    assert testing["batch_tests"] == 1
    assert testing["units_tested"] == 10
    assert testing["units_failed"] == 2
    assert testing["units_quarantined"] == 2
    assert testing["tests_last_30_days"] == 1


def test_fleet_metrics_section(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal"), ("mirror", "minor", "scratch")],
    )
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2027, 2, 1),
    )
    fleet = collect_metrics(db, as_of=DAY)["fleet"]
    assert fleet["by_result"] == {"pass": 0, "fail": 1}
    assert fleet["open_defects"] == 2
    assert fleet["open_critical_defects"] == 1
    assert fleet["vehicles_out_of_service"] == 1
    assert fleet["licences_active"] == 1
    assert fleet["licences_expiring_90_days"] == 1
    assert fleet["inspections_last_7_days"] == 1


def test_requests_metrics_section(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Old",
        requested_on=date(2026, 12, 1),
        priority="urgent",
    )
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="inspection",
        title="Fresh",
        requested_on=DAY,
    )
    requests = collect_metrics(db, as_of=DAY)["requests"]
    assert requests["total"] == 2
    assert requests["open_requests"] == 2
    assert requests["sla_breached_open"] == 1
    assert requests["open_urgent"] == 1
    assert requests["by_status"]["new"] == 2
