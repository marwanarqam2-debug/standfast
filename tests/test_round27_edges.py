"""Round-27 edge cases: thresholds, guards and exact arithmetic."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_disposal import CLOSE, OPEN
from tests.test_subcontractor_depth import seed

from standfast.catalogue import create_component
from standfast.disposal import (
    add_component_item,
    cancel_lot,
    create_lot,
    open_lot,
    record_bid,
)
from standfast.disposal_award import award_lot, relist_lot, settle_lot
from standfast.errors import StateError, ValidationError
from standfast.settings import set_setting
from standfast.store import Database
from standfast.subcontractor_capacity import capacity_horizon
from standfast.subcontractor_depth import add_rate, rate_lookup, resolve_defect, retire_rate
from standfast.weather import record_weather

DAY = date(2026, 12, 28)


def test_rain_limit_zero_disables_rain_breach(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="weather.rain_limit_mm", value=0)
    record = record_weather(
        db,
        actor=actor,
        kind="forecast",
        valid_date=DAY,
        condition="rain",
        wind_kmh=10,
        gust_kmh=15,
        rain_mm=100,
    )
    assert record["at_risk"] is False
    with pytest.raises(ValidationError):
        record_weather(
            db,
            actor=actor,
            kind="forecast",
            valid_date=DAY,
            condition="rain",
            wind_kmh=10,
            gust_kmh=15,
            temperature_c=99,
        )


def test_capacity_horizon_bounds(db: Database, actor: str) -> None:
    result = capacity_horizon(db, as_of=DAY, days=7)
    assert result["days"] == 7
    with pytest.raises(ValidationError):
        capacity_horizon(db, as_of=DAY, days=0)
    with pytest.raises(ValidationError):
        capacity_horizon(db, as_of=DAY, days=94)


def test_retired_rate_no_longer_covers(db: Database, actor: str) -> None:
    sub_id, _hire_id = seed(db, actor)
    rate = add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="hour",
        description="labourer",
        rate_cents=3_000,
        valid_from=date(2026, 1, 1),
    )
    retire_rate(db, actor=actor, rate_id=int(rate["id"]))
    lookup = rate_lookup(db, subcontractor_id=sub_id, rate_kind="hour", on_date=DAY)
    assert lookup["found"] is False


def test_disposal_component_availability_guard(db: Database, actor: str) -> None:
    component = create_component(
        db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=5
    )
    lot = create_lot(db, actor=actor, title="Tubes")
    with pytest.raises(StateError):
        add_component_item(
            db,
            actor=actor,
            lot_id=int(lot["id"]),
            component_id=int(component["id"]),
            quantity=6,
        )
    add_component_item(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        component_id=int(component["id"]),
        quantity=5,
    )
    other = create_lot(db, actor=actor, title="More tubes")
    with pytest.raises(StateError):
        add_component_item(
            db,
            actor=actor,
            lot_id=int(other["id"]),
            component_id=int(component["id"]),
            quantity=1,
        )


def test_settle_before_award_and_relist_cancelled(db: Database, actor: str) -> None:
    component = create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=10
    )
    lot = create_lot(db, actor=actor, title="Boards", reserve_cents=1_000)
    add_component_item(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        component_id=int(component["id"]),
        quantity=2,
        book_value_cents=500,
    )
    open_lot(db, actor=actor, lot_id=int(lot["id"]), opens_on=OPEN, closes_on=CLOSE)
    with pytest.raises(StateError):
        settle_lot(
            db,
            actor=actor,
            lot_id=int(lot["id"]),
            settled_on=CLOSE,
            payment_reference="BANK-1",
        )
    record_bid(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        bidder_name="Buyer",
        amount_cents=2_000,
        bid_on=OPEN,
    )
    award_lot(db, actor="pat", lot_id=int(lot["id"]), awarded_on=CLOSE)
    with pytest.raises(ValidationError):
        settle_lot(
            db,
            actor=actor,
            lot_id=int(lot["id"]),
            settled_on=date(2026, 12, 26),
            payment_reference="BANK-1",
        )
    cancelled = create_lot(db, actor=actor, title="Cancelled lot")
    cancel_lot(db, actor=actor, lot_id=int(cancelled["id"]), reason="no longer surplus")
    relisted = relist_lot(db, actor=actor, lot_id=int(cancelled["id"]))
    assert relisted["status"] == "draft"
    assert relisted["items"] == []


def test_resolved_defect_half_deduction(db: Database, actor: str) -> None:
    from standfast.subcontractor_depth import raise_defect
    from standfast.subcontractor_invoices import match_invoice, receive_invoice
    from standfast.subcontractor_scorecard import subcontractor_scorecard
    from standfast.subcontractor_work import complete_work_order, issue_work_order

    sub_id, hire_id = seed(db, actor)
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=100_000,
        scheduled_date=date(2026, 12, 1),
        hire_id=hire_id,
    )
    complete_work_order(
        db, actor="pat", work_order_id=int(order["id"]), completed_on=date(2026, 12, 1)
    )
    defect = raise_defect(
        db,
        actor=actor,
        work_order_id=int(order["id"]),
        severity="critical",
        description="unsecured board",
        raised_on=date(2026, 12, 1),
    )
    resolve_defect(
        db,
        actor="pat",
        defect_id=int(defect["id"]),
        resolved_on=date(2026, 12, 2),
        resolution="board secured and inspected",
    )
    invoice = receive_invoice(
        db,
        actor=actor,
        work_order_id=int(order["id"]),
        their_reference="INV-1",
        amount_cents=100_000,
        received_on=date(2026, 12, 3),
        due_on=date(2026, 12, 17),
    )
    match_invoice(db, actor=actor, invoice_id=int(invoice["id"]))
    card = subcontractor_scorecard(db, sub_id)
    # on-time 400 + defects (300 - 100/2) + invoice 300
    assert card["score"] == 950
