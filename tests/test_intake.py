"""Intake import: validation against the database, duplicates, dry run."""

from __future__ import annotations

import json

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.components import create_component
from standfast.errors import NotFoundError
from standfast.intake import get_batch, get_order, import_intake, list_batches, list_orders
from standfast.store import Database


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme Scaffolding")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Steel tube",
        category="tube",
        stock_total=500,
        weekly_hire_rate_cents=200,
    )
    return int(customer["id"])


def order(key: str, customer_id: int, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "idempotency_key": key,
        "kind": "hire",
        "customer_id": customer_id,
        "start_date": "2026-02-01",
        "end_date": "2026-02-15",
        "lines": [{"sku": "TUBE-48", "quantity": 100}],
    }
    base.update(overrides)
    return base


def import_json(db: Database, actor: str, orders: list[dict[str, object]], **kw: object) -> dict:
    return import_intake(
        db,
        actor=actor,
        source_name="acme-edi",
        format="json",
        file_name="orders.json",
        content=json.dumps({"orders": orders}),
        **kw,  # type: ignore[arg-type]
    )


def test_import_records_pending_orders_with_reference(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id)])
    assert report["exit_code"] == 0
    assert report["reference"] == "INB-000001"
    assert report["valid_count"] == 1 and report["invalid_count"] == 0
    stored = get_order(db, report["orders"][0]["id"])
    assert stored["status"] == "pending"
    assert stored["resolved_customer_name"] == "Acme Scaffolding"
    assert stored["lines"] == [{"sku": "TUBE-48", "quantity": 100, "weekly_rate_cents": None}]
    assert stored["errors"] == []
    batch = get_batch(db, report["id"])
    assert batch["orders"][0]["idempotency_key"] == "EDI-1"
    assert list_batches(db, source_name="acme-edi")[0]["id"] == report["id"]
    assert list_orders(db, status="pending")[0]["idempotency_key"] == "EDI-1"


def test_resent_key_is_duplicate_never_twice_pending(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id)])
    report = import_json(db, actor, [order("EDI-1", customer_id), order("EDI-2", customer_id)])
    assert report["exit_code"] == 1
    assert report["duplicate_count"] == 1 and report["valid_count"] == 1
    assert [o["status"] for o in report["orders"]] == ["duplicate", "pending"]
    assert len(list_orders(db, status="pending")) == 2


def test_duplicate_key_inside_one_file(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id), order("EDI-1", customer_id)])
    assert [o["status"] for o in report["orders"]] == ["pending", "duplicate"]


def test_invalid_order_does_not_claim_key_corrected_resend_works(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    bad = order("EDI-1", customer_id, lines=[{"sku": "NOPE-1", "quantity": 5}])
    report = import_json(db, actor, [bad])
    assert report["orders"][0]["status"] == "invalid"
    assert "component NOPE-1 does not exist" in report["orders"][0]["errors"]
    fixed = import_json(db, actor, [order("EDI-1", customer_id)])
    assert fixed["orders"][0]["status"] == "pending"


def test_customer_resolution_errors(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    create_customer(db, actor=actor, name="acme scaffolding")
    by_name = order("EDI-1", customer_id)
    del by_name["customer_id"]
    by_name["customer_name"] = "ACME SCAFFOLDING"
    unknown = order("EDI-2", 999)
    mismatch = order("EDI-3", customer_id, customer_name="Other Ltd")
    report = import_json(db, actor, [by_name, unknown, mismatch])
    errors = [" | ".join(o["errors"]) for o in report["orders"]]
    assert "matches 2 customers" in errors[0]
    assert "customer_id 999 does not exist" in errors[1]
    assert "no customer named 'Other Ltd'" in errors[2]
    assert report["invalid_count"] == 3


def test_site_must_belong_to_customer(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    other = create_customer(db, actor=actor, name="Other Ltd")
    site = create_site(db, actor=actor, customer_id=int(other["id"]), name="Depot")
    report = import_json(db, actor, [order("EDI-1", customer_id, site_id=int(site["id"]))])
    assert report["orders"][0]["status"] == "invalid"
    assert "belongs to customer" in report["orders"][0]["errors"][0]


def test_dry_run_validates_and_persists_nothing(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(
        db, actor, [order("EDI-1", customer_id), order("EDI-2", 999)], dry_run=True
    )
    assert report["dry_run"] is True and report["exit_code"] == 1
    assert report["valid_count"] == 1 and report["invalid_count"] == 1
    assert list_batches(db) == []
    assert list_orders(db) == []


def test_unknown_batch_and_order_are_not_found(db: Database) -> None:
    with pytest.raises(NotFoundError):
        get_batch(db, 42)
    with pytest.raises(NotFoundError):
        get_order(db, 42)
