"""Goods receipts: partial deliveries, over-receipt and stock pools."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, get_component
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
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


def _yard_location(db: Database, actor: str, capacity: int = 0) -> int:
    from standfast.yards import create_location, create_yard

    yard = create_yard(db, actor=actor, name="North Yard")
    location = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=capacity
    )
    return int(location["id"])


def test_receipt_put_away_locates_serviceable_stock(db: Database, actor: str) -> None:
    from standfast.analytics.yard import reconciliation_report

    order_id = _sent_order(db, actor)
    location_id = _yard_location(db, actor)
    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 20)],
        received_on=date(2026, 1, 9),
        location_id=location_id,
    )
    assert receipt["lines"][0]["location_code"] == "A1"
    rows = {(row["sku"], row["condition_pool"]): row for row in reconciliation_report(db)}
    # 10 pre-existing tubes are unlocated; the 20 received are shelved.
    tube = rows[("TUBE-48", "serviceable")]
    assert tube["located"] == 20
    assert tube["expected_in_yards"] == 30
    assert tube["unlocated"] == 10


def test_receipt_put_away_capacity_is_exact_and_atomic(db: Database, actor: str) -> None:
    order_id = _sent_order(db, actor)
    location_id = _yard_location(db, actor, capacity=25)
    with pytest.raises(ConflictError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("TUBE-48", 20), ("BOARD-225", 10)],
            received_on=date(2026, 1, 9),
            location_id=location_id,
        )
    assert exc.value.code == "location_capacity_exceeded"
    # Nothing was received: stock and order are untouched.
    assert get_component(db, "TUBE-48")["stock_total"] == 10
    assert get_purchase_order(db, order_id)["status"] == "sent"
    assert list_goods_receipts(db, purchase_order_id=order_id) == []
    # Exactly filling the location is allowed.
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 20), ("BOARD-225", 5)],
        received_on=date(2026, 1, 9),
        location_id=location_id,
    )
    assert get_purchase_order(db, order_id)["status"] == "part_received"


def test_receipt_put_away_refuses_blocked_location(db: Database, actor: str) -> None:
    from standfast.yards import set_location_status

    order_id = _sent_order(db, actor)
    location_id = _yard_location(db, actor)
    set_location_status(db, actor=actor, location_id=location_id, status="blocked")
    with pytest.raises(ConflictError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("TUBE-48", 1)],
            received_on=date(2026, 1, 9),
            location_id=location_id,
        )
    assert exc.value.code == "location_not_active"
    assert get_component(db, "TUBE-48")["stock_total"] == 10


def test_receipt_unknown_and_putaway_drift_refused(db: Database, actor: str) -> None:
    from standfast.catalogue import adjust_stock
    from standfast.yard_stock import put_away

    order_id = _sent_order(db, actor)
    with pytest.raises(NotFoundError):
        get_goods_receipt(db, 99)
    location_id = _yard_location(db, actor)
    # Shelve all 10 existing tubes, then write 5 off behind locations'
    # back: located (10) now exceeds expected in yards (5).
    put_away(db, actor=actor, sku="TUBE-48", location_id=location_id, quantity=10)
    adjust_stock(db, actor=actor, sku="TUBE-48", delta=-5, reason="stocktake write-off")
    with pytest.raises(ConflictError) as exc:
        receive_purchase_order(
            db,
            actor=actor,
            purchase_order_id=order_id,
            lines=[("TUBE-48", 5)],
            received_on=date(2026, 1, 9),
            location_id=location_id,
        )
    assert exc.value.code == "location_exceeds_stock"
    assert get_component(db, "TUBE-48")["stock_total"] == 5


def test_record_receipt_rejects_capped_at_received(db: Database, actor: str) -> None:
    from standfast.goods_receipts import record_receipt_rejects

    order_id = _sent_order(db, actor)
    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 20), ("BOARD-225", 10)],
        received_on=date(2026, 1, 9),
    )
    updated = record_receipt_rejects(
        db,
        actor=actor,
        receipt_id=int(receipt["id"]),
        lines=[("TUBE-48", 2)],
        reason="bent tubes",
    )
    assert updated["total_rejected_quantity"] == 2
    with pytest.raises(ConflictError) as caught:
        record_receipt_rejects(
            db,
            actor=actor,
            receipt_id=int(receipt["id"]),
            lines=[("TUBE-48", 19)],
            reason="more bent tubes",
        )
    assert caught.value.code == "receipt_reject_exceeds_received"
