"""Intake edge cases: CSV end to end, customer states, refusals."""

from __future__ import annotations

import pytest
from tests.test_intake import import_json, order, seed
from tests.test_intake_parse import CSV_HEADER

from standfast.catalogue import create_customer
from standfast.components import set_component_status
from standfast.errors import ValidationError
from standfast.intake import import_intake, list_orders
from standfast.intake_accept import accept_batch, reject_order
from standfast.store import Database


def test_csv_import_end_to_end(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    content = (
        CSV_HEADER + "\n"
        f"EDI-1,hire,{customer_id},,,2026-02-01,2026-02-15,,,,TUBE-48,100,\n"
        f"EDI-1,hire,{customer_id},,,2026-02-01,2026-02-15,,,,TUBE-48,5,\n"
    )
    # Second row repeats the SKU: combined-lines error, order invalid.
    report = import_intake(
        db,
        actor=actor,
        source_name="edi",
        format="CSV",
        file_name="orders.csv",
        content=content,
    )
    assert report["format"] == "csv"
    assert report["orders"][0]["status"] == "invalid"
    assert any("lines repeat a sku" in e for e in report["orders"][0]["errors"])


def test_closed_customer_hire_invalid_quote_invalid(db: Database, actor: str) -> None:
    seed(db, actor)
    closed = create_customer(db, actor=actor, name="Closed Ltd")
    with db.transaction() as conn:
        conn.execute("UPDATE customers SET status = 'closed' WHERE id = ?", (closed["id"],))
    report = import_json(
        db,
        actor,
        [
            order("EDI-1", int(closed["id"])),
            order("EDI-2", int(closed["id"]), kind="quote", valid_until="2026-01-20"),
        ],
    )
    assert [o["status"] for o in report["orders"]] == ["invalid", "invalid"]
    assert "cannot take new hires" in report["orders"][0]["errors"][0]
    assert "closed and cannot be quoted" in report["orders"][1]["errors"][0]


def test_on_hold_customer_quote_ok_hire_not(db: Database, actor: str) -> None:
    seed(db, actor)
    held = create_customer(db, actor=actor, name="Held Ltd")
    with db.transaction() as conn:
        conn.execute("UPDATE customers SET status = 'on_hold' WHERE id = ?", (held["id"],))
    report = import_json(
        db,
        actor,
        [
            order("EDI-1", int(held["id"])),
            order("EDI-2", int(held["id"]), kind="quote", valid_until="2026-01-20"),
        ],
    )
    assert [o["status"] for o in report["orders"]] == ["invalid", "pending"]


def test_retired_component_invalid(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    set_component_status(db, actor=actor, sku="TUBE-48", status="retired")
    report = import_json(db, actor, [order("EDI-1", customer_id)])
    assert report["orders"][0]["status"] == "invalid"
    assert "retired" in report["orders"][0]["errors"][0]


def test_reject_blank_reason_and_unknown_batch(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id)])
    with pytest.raises(ValidationError):
        reject_order(db, actor=actor, order_id=report["orders"][0]["id"], reason="  ")
    result = accept_batch(db, actor=actor, batch_id=999)
    assert result["attempted"] == 0 and result["exit_code"] == 0
    assert len(list_orders(db, status="pending")) == 1


def test_import_requires_actor_and_source(db: Database, actor: str) -> None:
    seed(db, actor)
    with pytest.raises(ValidationError):
        import_intake(
            db, actor=" ", source_name="edi", format="json", file_name="o.json", content="[]"
        )
    with pytest.raises(ValidationError):
        import_intake(
            db, actor=actor, source_name=" ", format="json", file_name="o.json", content="[]"
        )
