"""Accepting intake orders into draft hires/quotes; rejection; batches."""

from __future__ import annotations

import pytest
from tests.test_intake import import_json, order, seed

from standfast.errors import ValidationError
from standfast.hires import get_hire
from standfast.intake import get_order, list_orders
from standfast.intake_accept import accept_batch, accept_order, reject_order
from standfast.quotes import get_quote
from standfast.store import Database


def test_accept_hire_order_creates_draft_with_lines(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(
        db, actor, [order("EDI-1", customer_id, deposit_cents=1000, notes="Gate B")]
    )
    accepted = accept_order(db, actor=actor, order_id=report["orders"][0]["id"])
    assert accepted["status"] == "accepted"
    assert accepted["hire_reference"] == "SF-000001"
    hire = get_hire(db, int(accepted["hire_id"]))
    assert hire["status"] == "draft" and hire["deposit_cents"] == 1000
    assert hire["lines"][0]["sku"] == "TUBE-48" and hire["lines"][0]["quantity"] == 100
    assert hire["lines"][0]["weekly_rate_cents"] == 200  # catalogue rate resolved


def test_accept_quote_order_uses_sent_rate_and_valid_until(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    quote_order = order(
        "EDI-2",
        customer_id,
        kind="quote",
        valid_until="2026-01-20",
        lines=[{"sku": "TUBE-48", "quantity": 10, "weekly_rate_cents": 150}],
    )
    report = import_json(db, actor, [quote_order])
    accepted = accept_order(db, actor=actor, order_id=report["orders"][0]["id"])
    assert accepted["quote_reference"] == "Q-000001"
    quote = get_quote(db, int(accepted["quote_id"]))
    assert quote["status"] == "draft" and quote["valid_until"] == "2026-01-20"
    assert quote["lines"][0]["weekly_rate_cents"] == 150


def test_accept_is_once_only(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id)])
    order_id = report["orders"][0]["id"]
    accept_order(db, actor=actor, order_id=order_id)
    with pytest.raises(ValidationError) as exc:
        accept_order(db, actor=actor, order_id=order_id)
    assert exc.value.code == "intake_order_not_pending"


def test_reject_records_reason_and_claims_key(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id)])
    rejected = reject_order(
        db, actor=actor, order_id=report["orders"][0]["id"], reason="No capacity that week"
    )
    assert rejected["status"] == "rejected"
    assert rejected["reject_reason"] == "No capacity that week"
    resent = import_json(db, actor, [order("EDI-1", customer_id)])
    assert resent["orders"][0]["status"] == "duplicate"


def test_accept_batch_partial_failure_leaves_failed_pending(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id), order("EDI-2", customer_id)])
    # Retire the component after import: acceptance must fail whole,
    # leaving the order pending rather than a half-built hire.
    with db.transaction() as conn:
        conn.execute("UPDATE components SET status = 'retired' WHERE sku = 'TUBE-48'")
    result = accept_batch(db, actor=actor, batch_id=report["id"])
    assert result["attempted"] == 2 and result["failed"] == 2
    assert result["exit_code"] == 1
    assert len(list_orders(db, status="pending")) == 2
    with db.read() as conn:
        hires = conn.execute("SELECT COUNT(*) FROM hires").fetchone()[0]
    assert hires == 0


def test_accept_batch_all_pending(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    report = import_json(db, actor, [order("EDI-1", customer_id), order("EDI-2", customer_id)])
    result = accept_batch(db, actor=actor, batch_id=report["id"])
    assert result["accepted"] == 2 and result["exit_code"] == 0
    assert get_order(db, report["orders"][0]["id"])["status"] == "accepted"
