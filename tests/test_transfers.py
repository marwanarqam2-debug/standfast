from __future__ import annotations

import pytest

from standfast.analytics.yard import reconciliation_report
from standfast.catalogue import create_component
from standfast.components import get_component
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.transfers import (
    cancel_transfer,
    create_transfer,
    declare_transfer_variance,
    dispatch_transfer,
    list_transfers,
    receive_transfer,
)
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def _setup(db: Database) -> tuple[int, int, int, int]:
    """North/South yards with one location each; 50 tubes, 40 shelved north."""
    north = create_yard(db, actor="sam", name="North")
    south = create_yard(db, actor="sam", name="South")
    north_bay = create_location(db, actor="sam", yard_id=int(north["id"]), code="A1")
    south_bay = create_location(db, actor="sam", yard_id=int(south["id"]), code="B1")
    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=50,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    put_away(db, actor="sam", sku="TUBE-1", location_id=int(north_bay["id"]), quantity=40)
    return int(north["id"]), int(south["id"]), int(north_bay["id"]), int(south_bay["id"])


def test_transfer_lifecycle_conservation(db: Database) -> None:
    north, south, north_bay, south_bay = _setup(db)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 30, "serviceable")],
    )
    assert order["reference"] == "TRF-000001"
    assert order["status"] == "draft"
    order_id = int(order["id"])
    line_id = int(order["lines"][0]["id"])
    with pytest.raises(StateError):
        receive_transfer(
            db,
            actor="sam",
            order_id=order_id,
            line_id=line_id,
            location_id=south_bay,
            quantity=1,
        )
    order = dispatch_transfer(db, actor="sam", order_id=order_id)
    assert order["status"] == "dispatched"
    assert order["total_in_transit"] == 30
    # Reconciliation: expected 50-30 in transit = 20, located 10 north.
    rows = {row["condition_pool"]: row for row in reconciliation_report(db, sku="TUBE-1")}
    assert rows["serviceable"]["expected_in_yards"] == 20
    assert rows["serviceable"]["in_transit"] == 30
    assert rows["serviceable"]["located"] == 10
    assert rows["serviceable"]["unlocated"] == 10
    # Part receipt, then over-receipt refused exactly.
    order = receive_transfer(
        db,
        actor="sam",
        order_id=order_id,
        line_id=line_id,
        location_id=south_bay,
        quantity=25,
    )
    assert order["status"] == "part_received"
    with pytest.raises(ConflictError) as caught:
        receive_transfer(
            db,
            actor="sam",
            order_id=order_id,
            line_id=line_id,
            location_id=south_bay,
            quantity=6,
        )
    assert caught.value.code == "transfer_over_receipt"
    # Declare the missing 5 as variance: lost pool grows, order closes.
    order = declare_transfer_variance(
        db,
        actor="sam",
        order_id=order_id,
        line_id=line_id,
        quantity=5,
        reason="fell from truck",
    )
    assert order["status"] == "received"
    assert order["total_received"] == 25
    assert order["total_variance"] == 5
    component = get_component(db, "TUBE-1")
    assert component["stock_lost"] == 5
    rows = {row["condition_pool"]: row for row in reconciliation_report(db, sku="TUBE-1")}
    assert rows["serviceable"]["expected_in_yards"] == 45
    assert rows["serviceable"]["located"] == 35
    assert rows["serviceable"]["in_transit"] == 0


def test_dispatch_short_source_is_all_or_nothing(db: Database) -> None:
    north, south, north_bay, _south_bay = _setup(db)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 41, "serviceable")],
    )
    with pytest.raises(ConflictError) as caught:
        dispatch_transfer(db, actor="sam", order_id=int(order["id"]))
    assert caught.value.code == "transfer_source_insufficient"
    assert list_transfers(db, status="draft")[0]["id"] == order["id"]
    # Two lines on one shelf are checked combined.
    order2 = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[
            ("TUBE-1", north_bay, 25, "serviceable"),
            ("TUBE-1", north_bay, 16, "serviceable"),
        ],
    )
    with pytest.raises(ConflictError):
        dispatch_transfer(db, actor="sam", order_id=int(order2["id"]))


def test_transfer_validation_and_cancel(db: Database) -> None:
    north, south, north_bay, south_bay = _setup(db)
    with pytest.raises(ValidationError):
        create_transfer(
            db,
            actor="sam",
            from_yard_id=north,
            to_yard_id=north,
            lines=[("TUBE-1", north_bay, 1, "serviceable")],
        )
    with pytest.raises(ValidationError) as caught:
        create_transfer(
            db,
            actor="sam",
            from_yard_id=north,
            to_yard_id=south,
            lines=[("TUBE-1", south_bay, 1, "serviceable")],
        )
    assert caught.value.code == "transfer_source_yard_mismatch"
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 10, "serviceable")],
    )
    cancelled = cancel_transfer(
        db, actor="sam", order_id=int(order["id"]), reason="no longer needed"
    )
    assert cancelled["status"] == "cancelled"
    with pytest.raises(StateError):
        dispatch_transfer(db, actor="sam", order_id=int(order["id"]))


def test_receive_wrong_yard_and_capacity(db: Database) -> None:
    north, south, north_bay, _south_bay = _setup(db)
    small = create_location(db, actor="sam", yard_id=south, code="B2", capacity_units=5)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 10, "serviceable")],
    )
    order_id = int(order["id"])
    line_id = int(order["lines"][0]["id"])
    dispatch_transfer(db, actor="sam", order_id=order_id)
    with pytest.raises(ValidationError) as caught:
        receive_transfer(
            db,
            actor="sam",
            order_id=order_id,
            line_id=line_id,
            location_id=north_bay,
            quantity=1,
        )
    assert caught.value.code == "transfer_destination_yard_mismatch"
    with pytest.raises(ConflictError) as caught:
        receive_transfer(
            db,
            actor="sam",
            order_id=order_id,
            line_id=line_id,
            location_id=int(small["id"]),
            quantity=6,
        )
    assert caught.value.code == "location_capacity_exceeded"
    order = receive_transfer(
        db,
        actor="sam",
        order_id=order_id,
        line_id=line_id,
        location_id=int(small["id"]),
        quantity=5,
    )
    assert order["status"] == "part_received"


def test_damaged_pool_variance(db: Database) -> None:
    north, south, _north_bay, south_bay = _setup(db)
    quarantine = create_location(db, actor="sam", yard_id=north, code="Q1", kind="quarantine")
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 8 WHERE sku = 'TUBE-1'")
    put_away(
        db,
        actor="sam",
        sku="TUBE-1",
        location_id=int(quarantine["id"]),
        quantity=8,
        pool="damaged",
    )
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", int(quarantine["id"]), 8, "damaged")],
    )
    order_id = int(order["id"])
    line_id = int(order["lines"][0]["id"])
    dispatch_transfer(db, actor="sam", order_id=order_id)
    rows = {row["condition_pool"]: row for row in reconciliation_report(db, sku="TUBE-1")}
    assert rows["damaged"]["expected_in_yards"] == 0
    assert rows["damaged"]["in_transit"] == 8
    declare_transfer_variance(
        db,
        actor="sam",
        order_id=order_id,
        line_id=line_id,
        quantity=3,
        reason="scrapped en route",
    )
    component = get_component(db, "TUBE-1")
    assert component["stock_damaged"] == 5
    assert component["stock_lost"] == 3
    order = receive_transfer(
        db,
        actor="sam",
        order_id=order_id,
        line_id=line_id,
        location_id=south_bay,
        quantity=5,
    )
    assert order["status"] == "received"


def test_transfer_ageing_and_yard_summary(db: Database) -> None:
    from datetime import date, timedelta

    from standfast.transfer_reports import transfer_ageing, yard_stock_summary

    north, south, north_bay, _south_bay = _setup(db)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 30, "serviceable")],
    )
    dispatch_transfer(db, actor="sam", order_id=int(order["id"]))
    today = date.today()
    ageing = transfer_ageing(db, as_of=today + timedelta(days=8))
    assert len(ageing) == 1
    assert ageing[0]["in_transit_units"] == 30
    assert ageing[0]["in_transit_value_cents"] == 30 * 1800
    assert ageing[0]["age_days"] == 8
    assert ageing[0]["bucket"] == "over 7 days"
    assert transfer_ageing(db, as_of=today)[0]["bucket"] == "current"
    summary = {row["yard_name"]: row for row in yard_stock_summary(db)}
    assert summary["North"]["serviceable_units"] == 10
    assert summary["North"]["in_transit_out_units"] == 30
    assert summary["South"]["serviceable_units"] == 0
    assert summary["South"]["in_transit_in_units"] == 30
    assert summary["North"]["location_count"] == 1


def test_hire_fulfilment_across_yards(db: Database) -> None:
    from datetime import date

    from standfast.catalogue import create_customer
    from standfast.hires import add_line, create_hire
    from standfast.transfer_reports import hire_fulfilment_plan

    north, south, north_bay, south_bay = _setup(db)
    # 40 north + 10 south shelved of 50 owned.
    put_away(db, actor="sam", sku="TUBE-1", location_id=south_bay, quantity=10)
    customer = create_customer(db, actor="sam", name="Acme")
    hire = create_hire(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 21),
        expected_end_date=date(2027, 1, 4),
    )
    add_line(db, actor="sam", hire_id=int(hire["id"]), sku="TUBE-1", quantity=45)
    plan = hire_fulfilment_plan(db, hire_id=int(hire["id"]))
    assert plan["fulfillable"] is True
    assert plan["needs_transfer"] is True
    assert plan["units_by_yard"] == {"North": 40, "South": 5}
    assert plan["lines"][0]["shortfall"] == 0
    hire2 = create_hire(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 21),
        expected_end_date=date(2027, 1, 4),
    )
    add_line(db, actor="sam", hire_id=int(hire2["id"]), sku="TUBE-1", quantity=60)
    plan2 = hire_fulfilment_plan(db, hire_id=int(hire2["id"]))
    assert plan2["fulfillable"] is False
    assert plan2["total_shortfall"] == 10
    assert north != south and north_bay != south_bay


def test_fulfilment_transfers_draft_and_shortfall_refusal(db: Database) -> None:
    from datetime import date

    from standfast.catalogue import create_customer
    from standfast.hires import add_line, create_hire
    from standfast.transfer_reports import create_fulfilment_transfers

    north, south, _north_bay, south_bay = _setup(db)
    put_away(db, actor="sam", sku="TUBE-1", location_id=south_bay, quantity=10)
    customer = create_customer(db, actor="sam", name="Acme")
    hire = create_hire(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 21),
        expected_end_date=date(2027, 1, 4),
    )
    hire_id = int(hire["id"])
    add_line(db, actor="sam", hire_id=hire_id, sku="TUBE-1", quantity=45)
    result = create_fulfilment_transfers(db, actor="sam", hire_id=hire_id, to_yard_id=south)
    # Greedy allocator takes North first: 40 north + 5 south.
    assert result["already_local_units"] == 5
    assert len(result["transfer_orders"]) == 1
    order = result["transfer_orders"][0]
    assert order["from_yard_id"] == north and order["status"] == "draft"
    assert order["lines"][0]["quantity"] == 40
    # Shortfall refuses whole: no partial drafts.
    hire2 = create_hire(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 21),
        expected_end_date=date(2027, 1, 4),
    )
    add_line(db, actor="sam", hire_id=int(hire2["id"]), sku="TUBE-1", quantity=60)
    with pytest.raises(ConflictError) as caught:
        create_fulfilment_transfers(db, actor="sam", hire_id=int(hire2["id"]), to_yard_id=south)
    assert caught.value.code == "fulfilment_shortfall"
    assert len(list_transfers(db)) == 1


def test_transfer_note_document(db: Database) -> None:
    from standfast.documents.core import render_text
    from standfast.documents.operations import transfer_note_document

    north, south, north_bay, _south_bay = _setup(db)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=north,
        to_yard_id=south,
        lines=[("TUBE-1", north_bay, 10, "serviceable")],
    )
    dispatch_transfer(db, actor="sam", order_id=int(order["id"]))
    document = transfer_note_document(db, int(order["id"]))
    assert document["kind"] == "transfer_note"
    text = render_text(document)
    assert "Transfer Note" in text
    assert "10 in transit" in text
    assert "North" in text and "South" in text
