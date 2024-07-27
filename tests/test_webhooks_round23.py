"""Webhook events for testing, fleet and service requests."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_inspection
from standfast.requests import convert_request, create_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.webhook_sync import list_events, sync_webhooks
from standfast.webhooks import SUBSCRIBABLE_EVENT_TYPES, create_subscription
from standfast.workforce import create_vehicle

DAY = date(2026, 12, 25)


def test_round23_webhook_events(db: Database, actor: str) -> None:
    for event_type in (
        "component_test.recorded",
        "vehicle_inspection.recorded",
        "service_request.created",
        "service_request.converted",
    ):
        assert event_type in SUBSCRIBABLE_EVENT_TYPES
    create_subscription(
        db,
        actor=actor,
        name="ops",
        url="https://example.invalid/hook",
        event_types=[
            "component_test.recorded",
            "vehicle_inspection.recorded",
            "service_request.created",
            "service_request.converted",
        ],
        secret_ref="STANDFAST_HOOK_SECRET",
    )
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
        quantity_failed=1,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
    )
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
    )
    customer = create_customer(db, actor=actor, name="Acme Builders")
    request = create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Fix",
        requested_on=DAY,
    )
    convert_request(db, actor=actor, request_id=request["id"], scheduled_date=date(2026, 12, 28))
    sync_webhooks(db, actor=actor)
    event_types = {row["event_type"] for row in list_events(db)}
    assert event_types == {
        "component_test.recorded",
        "vehicle_inspection.recorded",
        "service_request.created",
        "service_request.converted",
    }
    # Re-sync queues nothing new.
    sync_webhooks(db, actor=actor)
    assert len(list_events(db)) == 4
