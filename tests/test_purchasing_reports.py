"""Supplier performance and purchase-order ageing reports."""

from __future__ import annotations

from datetime import date

from standfast.analytics.purchasing import supplier_report
from standfast.catalogue import create_component
from standfast.goods_receipts import receive_purchase_order
from standfast.purchasing import (
    add_purchase_order_line,
    cancel_purchase_order,
    create_purchase_order,
    send_purchase_order,
)
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price


def _supplier_with_order(db: Database, actor: str) -> tuple[int, int]:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube")
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1000,
        lead_days=5,
    )
    order = create_purchase_order(
        db, actor=actor, supplier_id=int(supplier["id"]), tax_rate_basis_points=2000
    )
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    return int(supplier["id"]), int(order["id"])


def test_supplier_report_spend_and_lead(db: Database, actor: str) -> None:
    _, order_id = _supplier_with_order(db, actor)
    create_supplier(db, actor=actor, name="IdleCo")
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 4)],
        received_on=date(2026, 1, 8),
    )
    rows = {row["supplier_name"]: row for row in supplier_report(db)}
    tube = rows["TubeCo"]
    assert tube["priced_components"] == 1
    assert tube["promised_lead_days"] == 5.0
    assert tube["orders_sent"] == 1
    assert tube["open_orders"] == 1
    assert tube["ordered_value_cents"] == 10000  # ex tax
    assert tube["received_value_cents"] == 4000
    assert tube["outstanding_value_cents"] == 6000
    assert tube["actual_lead_days"] is None  # not fully received yet
    idle = rows["IdleCo"]
    assert idle["orders_sent"] == 0
    assert idle["promised_lead_days"] is None
    assert idle["on_time_percent"] is None

    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 6)],
        received_on=date(2026, 1, 12),
    )
    tube = {row["supplier_name"]: row for row in supplier_report(db)}["TubeCo"]
    assert tube["orders_received"] == 1
    assert tube["actual_lead_days"] == 7.0  # sent 5th, complete 12th
    assert tube["on_time_orders"] == 0  # expected 10th
    assert tube["on_time_percent"] == 0.0
    assert tube["outstanding_value_cents"] == 0


def test_supplier_report_cancelled_remainder(db: Database, actor: str) -> None:
    _, order_id = _supplier_with_order(db, actor)
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 3)],
        received_on=date(2026, 1, 8),
    )
    cancel_purchase_order(db, actor=actor, purchase_order_id=order_id, reason="short shipped")
    tube = supplier_report(db)[0]
    assert tube["ordered_value_cents"] == 0  # cancelled orders leave ordered spend
    assert tube["received_value_cents"] == 3000  # but received goods were paid for
    assert tube["open_orders"] == 0


def test_purchase_order_ageing_buckets_and_boundaries(db: Database, actor: str) -> None:
    from standfast.analytics.purchasing import purchase_order_ageing

    _, order_id = _supplier_with_order(db, actor)  # sent 5 Jan, expected 10 Jan
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 4)],
        received_on=date(2026, 1, 8),
    )
    # Expected today: not overdue yet.
    rows = purchase_order_ageing(db, as_of=date(2026, 1, 10))
    assert len(rows) == 1
    assert rows[0]["age_days"] == 5
    assert rows[0]["days_overdue"] == 0
    assert rows[0]["bucket"] == "not_due"
    assert rows[0]["outstanding_quantity"] == 6
    assert rows[0]["outstanding_value_cents"] == 6000
    assert purchase_order_ageing(db, as_of=date(2026, 1, 17))[0]["bucket"] == "overdue_1_7"
    assert purchase_order_ageing(db, as_of=date(2026, 1, 18))[0]["bucket"] == "overdue_8_30"
    assert purchase_order_ageing(db, as_of=date(2026, 2, 9))[0]["bucket"] == "overdue_8_30"
    assert purchase_order_ageing(db, as_of=date(2026, 2, 10))[0]["bucket"] == "overdue_31_plus"


def test_ageing_excludes_drafts_and_completed(db: Database, actor: str) -> None:
    from standfast.analytics.purchasing import purchase_order_ageing

    supplier_id, order_id = _supplier_with_order(db, actor)
    draft = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(draft["id"]), sku="TUBE-48", quantity=5
    )
    assert [row["reference"] for row in purchase_order_ageing(db, as_of=date(2026, 2, 1))] == [
        "PO-000001"
    ]
    receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=order_id,
        lines=[("TUBE-48", 10)],
        received_on=date(2026, 1, 9),
    )
    assert purchase_order_ageing(db, as_of=date(2026, 2, 1)) == []
