"""Goods receipts: partial deliveries, over-receipt and stock pools."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, get_component
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.goods_receipts import (
    get_goods_receipt,
    list_goods_receipts,
    receive_purchase_order,
)
from standfast.purchasing import (
    add_purchase_order_line,
    cancel_purchase_order,
    create_purchase_order,
    get_purchase_order,
    send_purchase_order,
)
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price


def _sent_order(db: Database, actor: str) -> int:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=10)
    create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=4
    )
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1800,
        lead_days=5,
    )
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="BOARD-225",
        unit_price_cents=1200,
        lead_days=5,
    )
    order = create_purchase_order(db, actor=actor, supplier_id=int(supplier["id"]))
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=20
    )
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="BOARD-225", quantity=10
    )
    send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    return int(order["id"])


def test_partial_then_full_receipt_moves_stock_exactly(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 12)],
        received_on=date(2026, 1, 9),
    )
    assert receipt["reference"] == "GRN-000001"
    assert receipt["purchase_order_status"] == "part_received"
    assert receipt["total_quantity"] == 12
    assert get_component(db, "TUBE-48")["stock_total"] == 22
    assert get_component(db, "TUBE-48")["available"] == 22
    order = get_purchase_order(db, order_id)
    assert order["status"] == "part_received"
    assert order["received_quantity"] == 12
    assert order["outstanding_quantity"] == 18
    assert order["received_value_cents"] == 12 * 1800

    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 8), ("BOARD-225", 10)],
        received_on=date(2026, 1, 12),
    )
    assert receipt["purchase_order_status"] == "received"
    assert get_component(db, "TUBE-48")["stock_total"] == 30
    assert get_component(db, "BOARD-225")["stock_total"] == 14
    order = get_purchase_order(db, order_id)
    assert order["status"] == "received"
    assert order["outstanding_quantity"] == 0
    assert [row["reference"] for row in list_goods_receipts(db, purchase_order_id=order_id)] == [
        "GRN-000001",
        "GRN-000002",
    ]
    assert get_goods_receipt(db, int(receipt["id"]))["lines"][0]["sku"] == "BOARD-225"


def test_over_receipt_refused_exactly_and_atomically(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 20)],
        received_on=date(2026, 1, 9),
    )
    with pytest.raises(ConflictError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("BOARD-225", 10), ("TUBE-48", 1)],
            received_on=date(2026, 1, 10),
        )
    assert exc.value.code == "receipt_exceeds_outstanding"
    # The valid board line in the same receipt did not slip through.
    assert get_component(db, "BOARD-225")["stock_total"] == 4
    assert len(list_goods_receipts(db, purchase_order_id=order_id)) == 1
    # Exactly outstanding is allowed.
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("BOARD-225", 10)],
        received_on=date(2026, 1, 10),
    )
    assert get_purchase_order(db, order_id)["status"] == "received"


def test_receipt_guards(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    with pytest.raises(ValidationError):
        receive_purchase_order(db, actor=actor, purchase_order_id=order_id, lines=[])
    with pytest.raises(ValidationError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("TUBE-48", 1), ("TUBE-48", 2)],
        )
    assert exc.value.code == "receipt_line_duplicate"
    with pytest.raises(ValidationError) as exc:
        receive_purchase_order(
            db, actor=actor, purchase_order_id=order_id, lines=[("COUPLER-1", 1)]
        )
    assert exc.value.code == "receipt_line_not_on_order"
    with pytest.raises(ValidationError):
        receive_purchase_order(db, actor=actor, purchase_order_id=order_id, lines=[("TUBE-48", 0)])
    with pytest.raises(ValidationError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("TUBE-48", 1)],
            received_on=date(2026, 1, 4),
        )
    assert exc.value.code == "date_range_invalid"


def test_cannot_receive_against_draft_or_cancelled(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    supplier_id = int(get_purchase_order(db, order_id)["supplier_id"])
    draft = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(draft["id"]), sku="TUBE-48", quantity=5
    )
    with pytest.raises(StateError):
        receive_purchase_order(
            db, actor=actor, purchase_order_id=int(draft["id"]), lines=[("TUBE-48", 5)]
        )
    cancel_purchase_order(
        db, actor=actor, purchase_order_id=int(draft["id"]), reason="changed mind"
    )
    with pytest.raises(StateError):
        receive_purchase_order(
            db, actor=actor, purchase_order_id=int(draft["id"]), lines=[("TUBE-48", 5)]
        )


def test_cancel_part_received_keeps_received_stock(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 7)],
        received_on=date(2026, 1, 9),
    )
    cancelled = cancel_purchase_order(
        db, actor=actor, purchase_order_id=order_id, reason="supplier short-shipped the rest"
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["received_quantity"] == 7
    assert cancelled["outstanding_quantity"] == 23
    assert get_component(db, "TUBE-48")["stock_total"] == 17  # received stock stays
    with pytest.raises(StateError):
        receive_purchase_order(db, actor=actor, purchase_order_id=order_id, lines=[("TUBE-48", 1)])


def test_fully_received_order_cannot_cancel(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 20), ("BOARD-225", 10)],
        received_on=date(2026, 1, 9),
    )
    with pytest.raises(StateError):
        cancel_purchase_order(db, actor=actor, purchase_order_id=order_id, reason="too late")
