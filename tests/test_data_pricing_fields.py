from __future__ import annotations

import json

from standfast.catalogue import create_component, create_customer, get_component, get_customer
from standfast.data_export import export_json
from standfast.data_import import import_rows
from standfast.notifications import (
    set_contact_preferences,
)
from standfast.pricing import set_customer_pricing
from standfast.store import Database


def test_export_import_roundtrip_pricing_contact_volume(db: Database, actor: str, tmp_path) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    set_customer_pricing(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        pricing_tier="trade",
        discount_basis_points=1000,
    )
    set_contact_preferences(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        contact_channel="sms",
        notifications_opt_out=True,
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=10,
        volume_litres=40,
    )
    envelope = export_json(db, actor=actor)
    customers = envelope["entities"]["customers"]
    assert customers[0]["pricing_tier"] == "trade"
    assert customers[0]["contact_channel"] == "sms"
    assert envelope["entities"]["components"][0]["volume_litres"] == 40

    fresh = Database(tmp_path / "fresh.db")
    fresh.initialise()
    report = import_rows(
        fresh,
        actor=actor,
        entity="customers",
        rows=[(1, customers[0])],
        on_duplicate="refuse",
        dry_run=False,
        source_name="export.json",
    )
    assert report["failed"] == 0, report
    imported = get_customer(fresh, 1)
    assert imported["pricing_tier"] == "trade"
    assert imported["discount_basis_points"] == 1000
    assert imported["contact_channel"] == "sms"
    assert imported["notifications_opt_out"] == 1
    report = import_rows(
        fresh,
        actor=actor,
        entity="components",
        rows=[(1, envelope["entities"]["components"][0])],
        on_duplicate="refuse",
        dry_run=False,
        source_name="export.json",
    )
    assert report["failed"] == 0, report
    assert get_component(fresh, "BOARD-225")["volume_litres"] == 40
    assert json.dumps(envelope)  # serialisable


def test_export_includes_pricing_and_notification_entities(db: Database, actor: str) -> None:
    from standfast.data_export import export_csv
    from standfast.notification_templates import install_default_templates
    from standfast.pricing import create_price_list, set_price_list_item

    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=1)
    price_list = create_price_list(db, actor=actor, name="Trade")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
    )
    install_default_templates(db, actor=actor)
    envelope = export_json(db, actor=actor)
    assert envelope["entities"]["price_lists"][0]["items"][0]["weekly_rate_cents"] == 800
    assert envelope["counts"]["notification_templates"] == 30
    assert envelope["counts"]["notifications"] == 0
    csv_result = export_csv(db, actor=actor, entity="price_list_items")
    assert "weekly_rate_cents" in str(csv_result["content"]).splitlines()[0]
