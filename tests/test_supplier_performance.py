"""Supplier scorecard arithmetic, ranking and review segregation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component
from standfast.errors import ConflictError
from standfast.goods_receipts import receive_purchase_order, record_receipt_rejects
from standfast.purchasing import (
    add_purchase_order_line,
    create_purchase_order,
    send_purchase_order,
)
from standfast.store import Database
from standfast.supplier_performance import (
    cancel_supplier_review,
    decide_supplier_review,
    list_supplier_reviews,
    open_supplier_review,
    supplier_ranking,
    supplier_review_summary,
    supplier_scorecard,
)
from standfast.suppliers import create_supplier, set_supplier_price


def _supplier_with_order(db: Database, actor: str, *, received_on: date, rejects: int = 0) -> int:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=0)
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-48",
        unit_price_cents=1000,
        lead_days=5,
    )
    order = create_purchase_order(db, actor=actor, supplier_id=int(supplier["id"]))
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-48", quantity=10
    )
    send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        lines=[("TUBE-48", 10)],
        received_on=received_on,
    )
    if rejects:
        record_receipt_rejects(
            db,
            actor=actor,
            receipt_id=int(receipt["id"]),
            lines=[("TUBE-48", rejects)],
            reason="bent",
        )
    return int(supplier["id"])


def test_scorecard_exact_legs(db: Database, actor: str) -> None:
    # Expected 2026-01-10 (sent 01-05 + 5 lead days); received on
    # time, 1 of 10 rejected, price unchanged since ordering.
    supplier_id = _supplier_with_order(db, actor, received_on=date(2026, 1, 10), rejects=1)
    card = supplier_scorecard(db, supplier_id)
    assert card["lead_bp"] == 10000
    assert card["quality_bp"] == 9000
    assert card["price_bp"] == 10000
    # (10000*4000 + 9000*3500 + 10000*2500) / 10000 = 9650
    assert card["score_bp"] == 9650
    assert card["band"] == "preferred"


def test_late_delivery_and_price_move(db: Database, actor: str) -> None:
    supplier_id = _supplier_with_order(db, actor, received_on=date(2026, 1, 20))
    set_supplier_price(
        db, actor=actor, supplier_id=supplier_id, sku="TUBE-48", unit_price_cents=1250
    )
    card = supplier_scorecard(db, supplier_id)
    assert card["lead_bp"] == 0
    assert card["quality_bp"] == 10000
    # ordered 1000 vs current 1250: variance 2000bp, leg 8000
    assert card["price_bp"] == 8000
    # (0*4000 + 10000*3500 + 8000*2500) / 10000 = 5500
    assert card["score_bp"] == 5500
    assert card["band"] == "watch"


def test_unscored_supplier_ranks_last(db: Database, actor: str) -> None:
    supplier_id = _supplier_with_order(db, actor, received_on=date(2026, 1, 10))
    create_supplier(db, actor=actor, name="NewCo")
    ranking = supplier_ranking(db)
    assert ranking[0]["supplier_id"] == supplier_id
    assert ranking[0]["rank"] == 1
    assert ranking[-1]["supplier_name"] == "NewCo"
    assert ranking[-1]["score_bp"] is None
    assert ranking[-1]["rank"] is None


def test_review_decision_segregated(db: Database, actor: str) -> None:
    supplier_id = _supplier_with_order(db, actor, received_on=date(2026, 1, 10))
    case = open_supplier_review(
        db, actor=actor, supplier_id=supplier_id, opened_on=date(2026, 2, 1)
    )
    assert case["reference"] == "SREV-000001"
    assert case["score_bp"] == 10000
    with pytest.raises(ConflictError) as caught:
        open_supplier_review(db, actor="pat", supplier_id=supplier_id)
    assert caught.value.code == "supplier_review_open"
    with pytest.raises(ConflictError) as caught:
        decide_supplier_review(
            db, actor=actor, case_id=int(case["id"]), decision="preferred", reason="great"
        )
    assert caught.value.code == "supplier_review_segregated"
    decided = decide_supplier_review(
        db,
        actor="pat",
        case_id=int(case["id"]),
        decision="preferred",
        reason="on time, clean goods",
        decided_on=date(2026, 2, 2),
    )
    assert decided["status"] == "decided"
    summary = supplier_review_summary(db)
    assert summary["by_decision"]["preferred"] == 1
    assert len(list_supplier_reviews(db, status="decided")) == 1


def test_review_cancel(db: Database, actor: str) -> None:
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    case = open_supplier_review(db, actor=actor, supplier_id=int(supplier["id"]))
    assert case["score_bp"] is None
    cancelled = cancel_supplier_review(
        db, actor=actor, case_id=int(case["id"]), reason="opened in error"
    )
    assert cancelled["status"] == "cancelled"


def test_review_ageing_buckets(db: Database, actor: str) -> None:
    from standfast.supplier_performance import supplier_review_ageing

    supplier = create_supplier(db, actor=actor, name="TubeCo")
    open_supplier_review(
        db, actor=actor, supplier_id=int(supplier["id"]), opened_on=date(2026, 1, 1)
    )
    ageing = supplier_review_ageing(db, as_of=date(2026, 3, 15))
    assert ageing["buckets"] == {"0_7": 0, "8_30": 0, "31_60": 0, "over_60": 1}
    assert ageing["open_cases"][0]["days_open"] == 73
    young = supplier_review_ageing(db, as_of=date(2026, 1, 5))
    assert young["buckets"]["0_7"] == 1


def test_review_edge_refusals(db: Database, actor: str) -> None:
    from standfast.errors import ValidationError

    supplier = create_supplier(db, actor=actor, name="TubeCo")
    case = open_supplier_review(
        db, actor=actor, supplier_id=int(supplier["id"]), opened_on=date(2026, 2, 1)
    )
    with pytest.raises(ValidationError) as caught:
        decide_supplier_review(
            db,
            actor="pat",
            case_id=int(case["id"]),
            decision="approved",
            reason="early",
            decided_on=date(2026, 1, 31),
        )
    assert caught.value.code == "supplier_review_decided_before_open"
    with pytest.raises(ValidationError):
        decide_supplier_review(
            db, actor="pat", case_id=int(case["id"]), decision="blacklist", reason="no"
        )
    with pytest.raises(ValidationError):
        cancel_supplier_review(db, actor=actor, case_id=int(case["id"]), reason="  ")
    card = supplier_scorecard(db, int(supplier["id"]))
    assert card["score_bp"] is None and card["band"] is None
    assert card["quality_bp"] is None and card["lead_bp"] is None


def test_scorecard_unpriced_lines_excluded(db: Database, actor: str) -> None:
    from standfast.suppliers import remove_supplier_price

    supplier_id = _supplier_with_order(db, actor, received_on=date(2026, 1, 10))
    remove_supplier_price(db, actor=actor, supplier_id=supplier_id, sku="TUBE-48")
    card = supplier_scorecard(db, supplier_id)
    assert card["price_bp"] is None
    assert card["unpriced_lines"] == 1
    # Lead and quality renormalise: both perfect, score perfect.
    assert card["score_bp"] == 10000
