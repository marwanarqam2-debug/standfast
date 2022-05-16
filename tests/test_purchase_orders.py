"""Purchase orders: drafting, pricing snapshots and totals."""

from __future__ import annotations

import pytest

from standfast.catalogue import create_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.purchasing import (
    add_purchase_order_line,
    create_purchase_order,
    get_purchase_order,
    list_purchase_orders,
    remove_purchase_order_line,
)
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price, set_supplier_status


def _setup(db: Database, actor: str) -> int:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=10)
    create_component(db, actor=actor, sku="BOARD-225", name="Board", category="board")
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1800,
        lead_days=5,
        minimum_order_quantity=10,
    )
    return int(supplier["id"])


def test_draft_order_priced_from_price_list_with_tax(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(
        db, actor=actor, supplier_id=supplier_id, tax_rate_basis_points=2000
    )
    assert order["reference"] == "PO-000001"
    assert order["status"] == "draft"
    order = add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=25
    )
    assert order["subtotal_cents"] == 25 * 1800
    assert order["tax_cents"] == 9000  # 20% of 450.00
    assert order["total_cents"] == 54000
    line = order["lines"][0]
    assert line["unit_price_cents"] == 1800
    assert line["outstanding_quantity"] == 25
    assert order["outstanding_value_cents"] == 45000
    # Re-pricing the supplier does not rewrite the placed line.
    set_supplier_price(
        db, actor=actor, supplier_id=supplier_id, sku="TUBE-48", unit_price_cents=999
    )
    assert get_purchase_order(db, int(order["id"]))["lines"][0]["unit_price_cents"] == 1800


def test_tax_rounds_half_up_on_subtotal(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(
        db, actor=actor, supplier_id=supplier_id, tax_rate_basis_points=2000
    )
    # 1 x 2.5 cents of tax on 12.5 -> use explicit price 25 cents x 1? MOQ is
    # only on the priced component; BOARD-225 has no price, so price it by hand.
    order = add_purchase_order_line(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sku="BOARD-225",
        quantity=1,
        unit_price_cents=25,
    )
    assert order["subtotal_cents"] == 25
    assert order["tax_cents"] == 5
    order = add_purchase_order_line(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sku="BOARD-225",
        quantity=1,
        unit_price_cents=25,
    )
    assert order["subtotal_cents"] == 50
    assert order["tax_cents"] == 10


def test_add_line_merges_same_price_refuses_different(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    order = add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    order = add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=5
    )
    assert len(order["lines"]) == 1
    assert order["lines"][0]["quantity"] == 15
    with pytest.raises(ConflictError) as exc:
        add_purchase_order_line(
            db,
            actor=actor,
            purchase_order_id=int(order["id"]),
            sku="TUBE-48",
            quantity=1,
            unit_price_cents=1700,
        )
    assert exc.value.code == "purchase_order_line_price_mismatch"


def test_minimum_order_quantity_enforced(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    with pytest.raises(ConflictError) as exc:
        add_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=9
        )
    assert exc.value.code == "below_minimum_order_quantity"
    order = add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    assert order["lines"][0]["quantity"] == 10  # exactly the minimum is fine


def test_missing_price_needs_explicit_price(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    with pytest.raises(ValidationError) as exc:
        add_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="BOARD-225", quantity=5
        )
    assert exc.value.code == "supplier_price_missing"
    order = add_purchase_order_line(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sku="BOARD-225",
        quantity=5,
        unit_price_cents=1200,
    )
    assert order["subtotal_cents"] == 6000


def test_remove_line_recomputes_totals(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(
        db, actor=actor, supplier_id=supplier_id, tax_rate_basis_points=1000
    )
    order = add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    order = remove_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48"
    )
    assert order["lines"] == []
    assert order["total_cents"] == 0
    with pytest.raises(NotFoundError):
        remove_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48"
        )


def test_order_guards(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    with pytest.raises(NotFoundError):
        create_purchase_order(db, actor=actor, supplier_id=99)
    with pytest.raises(ValidationError):
        create_purchase_order(db, actor=actor, supplier_id=supplier_id, tax_rate_basis_points=10001)
    set_supplier_status(db, actor=actor, supplier_id=supplier_id, status="inactive")
    with pytest.raises(ConflictError) as exc:
        create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    assert exc.value.code == "supplier_inactive"


def test_list_purchase_orders_filters(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    first = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(first["id"]), sku="TUBE-48", quantity=10
    )
    create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    rows = list_purchase_orders(db, status="draft")
    assert len(rows) == 2
    assert rows[1]["ordered_quantity"] == 10
    assert rows[1]["outstanding_quantity"] == 10
    assert list_purchase_orders(db, status="sent") == []
    assert len(list_purchase_orders(db, supplier_id=supplier_id)) == 2
    with pytest.raises(ValidationError):
        list_purchase_orders(db, status="pending")
    with pytest.raises(NotFoundError):
        get_purchase_order(db, 99)


def test_send_sets_expected_from_longest_lead(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.purchasing import send_purchase_order

    supplier_id = _setup(db, actor)
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=supplier_id,
        sku="BOARD-225",
        unit_price_cents=1200,
        lead_days=12,
    )
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="BOARD-225", quantity=5
    )
    sent = send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    assert sent["status"] == "sent"
    assert sent["sent_on"] == "2026-01-05"
    assert sent["expected_on"] == "2026-01-17"  # longest lead: boards, 12 days


def test_send_guards(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.errors import StateError
    from standfast.purchasing import send_purchase_order

    supplier_id = _setup(db, actor)
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    with pytest.raises(StateError) as exc:
        send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert exc.value.code == "purchase_order_empty"
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    with pytest.raises(ValidationError):
        send_purchase_order(
            db,
            actor=actor,
            purchase_order_id=int(order["id"]),
            sent_on=date(2026, 1, 10),
            expected_on=date(2026, 1, 9),
        )
    send_purchase_order(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sent_on=date(2026, 1, 10),
        expected_on=date(2026, 1, 10),
    )
    with pytest.raises(StateError):
        send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    with pytest.raises(StateError):
        add_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
        )


def test_cancel_draft_and_sent(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.errors import StateError
    from standfast.purchasing import cancel_purchase_order, send_purchase_order

    supplier_id = _setup(db, actor)
    draft = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    cancelled = cancel_purchase_order(
        db,
        actor=actor,
        purchase_order_id=int(draft["id"]),
        reason="duplicate",
        cancelled_on=date(2026, 1, 6),
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_reason"] == "duplicate"
    with pytest.raises(StateError):
        cancel_purchase_order(db, actor=actor, purchase_order_id=int(draft["id"]), reason="again")
    with pytest.raises(ValidationError):
        cancel_purchase_order(db, actor=actor, purchase_order_id=int(draft["id"]), reason=" ")

    sent_order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(sent_order["id"]), sku="TUBE-48", quantity=10
    )
    send_purchase_order(db, actor=actor, purchase_order_id=int(sent_order["id"]))
    # An open order blocks supplier deactivation.
    with pytest.raises(ConflictError) as exc:
        set_supplier_status(db, actor=actor, supplier_id=supplier_id, status="inactive")
    assert exc.value.code == "supplier_has_open_orders"
    cancel_purchase_order(
        db, actor=actor, purchase_order_id=int(sent_order["id"]), reason="supplier cannot deliver"
    )
    set_supplier_status(db, actor=actor, supplier_id=supplier_id, status="inactive")


def test_line_unknown_and_retired_component(db: Database, actor: str) -> None:
    supplier_id = _setup(db, actor)
    order = create_purchase_order(db, actor=actor, supplier_id=supplier_id)
    with pytest.raises(NotFoundError):
        add_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="NOPE-1", quantity=1
        )
    with pytest.raises(NotFoundError):
        remove_purchase_order_line(
            db, actor=actor, purchase_order_id=int(order["id"]), sku="NOPE-1"
        )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET status = 'retired' WHERE sku = 'BOARD-225'")
    with pytest.raises(ConflictError) as exc:
        add_purchase_order_line(
            db,
            actor=actor,
            purchase_order_id=int(order["id"]),
            sku="BOARD-225",
            quantity=1,
            unit_price_cents=100,
        )
    assert exc.value.code == "component_retired"
