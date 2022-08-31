"""Delivery notes: structured data and plain-text rendering."""

from __future__ import annotations

import pytest
from tests.test_delivery_lifecycle import seed_delivery

from standfast.delivery_lifecycle import complete_delivery, dispatch_delivery, load_delivery
from standfast.delivery_note import delivery_note
from standfast.documents.core import render_text
from standfast.documents.operations import delivery_note_document
from standfast.errors import NotFoundError
from standfast.store import Database


def test_delivery_note_data(db: Database, actor: str) -> None:
    delivery_id, _, _ = seed_delivery(db, actor)
    note = delivery_note(db, delivery_id)
    assert note["reference"] == "DLV-000001"
    assert note["kind"] == "delivery"
    assert note["hire_reference"] == "SF-000001"
    assert note["customer_name"] == "Acme Builders"
    assert note["vehicle_registration"] == "SF24 ABC"
    assert note["driver_name"] == "Dee Driver"
    assert note["total_quantity"] == 70
    assert note["total_weight_kg"] == "800.000"
    board = note["lines"][0]
    assert board["sku"] == "BOARD-225"
    assert board["line_weight_kg"] == "600.000"
    assert note["charge"]["total_cents"] == 5000
    assert note["proof"]["received_by"] is None
    with pytest.raises(NotFoundError):
        delivery_note(db, 999)


def test_render_delivery_note_text(db: Database, actor: str) -> None:
    delivery_id, _, _ = seed_delivery(db, actor)
    load_delivery(db, actor=actor, delivery_id=delivery_id)
    dispatch_delivery(db, actor=actor, delivery_id=delivery_id)
    complete_delivery(
        db,
        actor=actor,
        delivery_id=delivery_id,
        received_by="Jo Mercer",
        condition_notes=[("BOARD-225", "all sound")],
        waiting_minutes=31,
    )
    text = render_text(delivery_note_document(db, delivery_id))
    assert "Delivery Note DLV-000001" in text
    assert "Status: delivered" in text
    assert "BOARD-225" in text
    assert "all sound" in text
    assert "Totals: 70 units, 800.000 kg" in text
    assert "Charge: base 50.00 + distance 0.00 + waiting 12.50 (31 min) = 62.50" in text
    assert "Received by: Jo Mercer" in text
