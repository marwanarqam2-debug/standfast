"""Day board carries testing, fleet and request sections."""

from __future__ import annotations

from datetime import date

from standfast.board import day_board
from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_inspection
from standfast.requests import create_request
from standfast.store import Database
from standfast.testing import create_regime
from standfast.workforce import create_vehicle

DAY = date(2026, 12, 25)


def test_board_round23_sections(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal"), ("mirror", "minor", "scratch")],
    )
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Old",
        requested_on=date(2026, 12, 1),
    )
    board = day_board(db, on_date=DAY)
    assert board["counts"]["testing_overdue"] == 1
    assert board["testing_overdue"][0]["sku"] == "TUBE-48-3M"
    assert board["counts"]["vehicles_out_of_service"] == 1
    assert board["vehicles_out_of_service"][0]["item"] == "brakes"
    assert board["counts"]["requests_sla_breached"] == 1
    assert board["requests_sla_breached"][0]["reference"] == "REQ-000001"
