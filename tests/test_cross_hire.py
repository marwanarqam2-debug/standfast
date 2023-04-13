"""Cross-hire: borrowed availability, conservation, return caps."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.components import get_component
from standfast.cross_hire import (
    cancel_cross_hire,
    create_cross_hire,
    receive_cross_hire,
    return_cross_hire,
)
from standfast.errors import StateError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.store import Database


def seed(db: Database, actor: str, *, stock: int = 5) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=stock,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )


def _order(db: Database, actor: str, quantity: int = 10) -> dict:
    return create_cross_hire(
        db,
        actor=actor,
        supplier_name="Rival Hire Co",
        sku="TUBE-48",
        quantity=quantity,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
    )


def test_borrowed_units_join_availability_distinctly(db: Database, actor: str) -> None:
    seed(db, actor)
    order = _order(db, actor)
    assert order["reference"] == "XHO-000001"
    received = receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=10, received_on=date(2026, 2, 2)
    )
    assert received["status"] == "received"
    assert received["period_cost_cents"] == 10 * 600 * 2
    component = get_component(db, "TUBE-48")
    assert component["stock_total"] == 5  # owned pool untouched
    assert component["cross_hired"] == 10
    assert component["owned_available"] == 5
    assert component["available"] == 15


def test_reserve_against_borrowed_stock(db: Database, actor: str) -> None:
    seed(db, actor)
    order = _order(db, actor)
    receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=10, received_on=date(2026, 2, 2)
    )
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 3),
        expected_end_date=date(2026, 2, 17),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=12)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    component = get_component(db, "TUBE-48")
    assert component["available"] == 3
    assert component["owned_available"] == -7  # shortfall stays visible
    # Only the 3 uncommitted borrowed units can go back.
    with pytest.raises(StateError):
        return_cross_hire(
            db,
            actor=actor,
            order_id=order["id"],
            quantity=4,
            returned_on=date(2026, 2, 10),
        )
    returned = return_cross_hire(
        db,
        actor=actor,
        order_id=order["id"],
        quantity=3,
        returned_on=date(2026, 2, 10),
    )
    assert returned["status"] == "part_returned"
    assert get_component(db, "TUBE-48")["available"] == 0


def test_over_receipt_and_over_return_refused(db: Database, actor: str) -> None:
    seed(db, actor)
    order = _order(db, actor, quantity=4)
    with pytest.raises(ValidationError):
        receive_cross_hire(
            db,
            actor=actor,
            order_id=order["id"],
            quantity=5,
            received_on=date(2026, 2, 2),
        )
    receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=4, received_on=date(2026, 2, 2)
    )
    with pytest.raises(ValidationError):
        return_cross_hire(
            db,
            actor=actor,
            order_id=order["id"],
            quantity=5,
            returned_on=date(2026, 2, 10),
        )
    done = return_cross_hire(
        db,
        actor=actor,
        order_id=order["id"],
        quantity=3,
        returned_on=date(2026, 2, 10),
        written_off_quantity=1,
    )
    assert done["status"] == "returned"
    component = get_component(db, "TUBE-48")
    assert component["stock_total"] == 5 and component["cross_hired"] == 0


def test_cancel_rules(db: Database, actor: str) -> None:
    seed(db, actor)
    order = _order(db, actor)
    receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=2, received_on=date(2026, 2, 2)
    )
    with pytest.raises(StateError):
        cancel_cross_hire(db, actor=actor, order_id=order["id"], reason="no longer needed")
    return_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=2, returned_on=date(2026, 2, 9)
    )
    cancelled = cancel_cross_hire(
        db, actor=actor, order_id=order["id"], reason="balance not needed"
    )
    assert cancelled["status"] == "cancelled"


def test_margin_overdue_and_exposure_reports(db: Database, actor: str) -> None:
    from standfast.cross_hire_reports import (
        cross_hire_exposure_report,
        cross_hire_margin_report,
        cross_hire_overdue_report,
    )

    seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 3),
        expected_end_date=date(2026, 2, 17),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=12)
    order = create_cross_hire(
        db,
        actor=actor,
        supplier_name="Rival Hire Co",
        sku="TUBE-48",
        quantity=10,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
        hire_id=int(hire["id"]),
    )
    receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=10, received_on=date(2026, 2, 2)
    )
    rows = cross_hire_margin_report(db, as_of=date(2026, 2, 10))
    assert len(rows) == 1
    # Revenue 12 x 1000 x 2 weeks; cost 10 x 600 x 2 weeks.
    assert rows[0]["hire_revenue_cents"] == 24_000
    assert rows[0]["period_cost_cents"] == 12_000
    assert rows[0]["margin_cents"] == 12_000
    assert cross_hire_overdue_report(db, as_of=date(2026, 2, 16)) == []
    overdue = cross_hire_overdue_report(db, as_of=date(2026, 2, 23))
    assert len(overdue) == 1
    assert overdue[0]["days_overdue"] == 7
    assert overdue[0]["overdue_cost_cents"] == 10 * 600 * 1
    exposure = cross_hire_exposure_report(db, as_of=date(2026, 2, 23))
    assert exposure[0]["on_hand_quantity"] == 10
    assert exposure[0]["overdue_orders"] == 1


def test_extend_cross_hire_forward_only(db: Database, actor: str) -> None:
    from standfast.cross_hire import extend_cross_hire
    from standfast.errors import ValidationError

    seed(db, actor)
    order = _order(db, actor)
    receive_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=10, received_on=date(2026, 2, 2)
    )
    with pytest.raises(ValidationError):
        extend_cross_hire(
            db,
            actor=actor,
            order_id=order["id"],
            new_period_to=date(2026, 2, 16),
            reason="same end",
        )
    extended = extend_cross_hire(
        db,
        actor=actor,
        order_id=order["id"],
        new_period_to=date(2026, 3, 2),
        reason="hire overran",
    )
    assert extended["period_to"] == "2026-03-02"
    # 2026-02-02 to 2026-03-02 is four chargeable weeks.
    assert extended["chargeable_weeks"] == 4
    assert extended["period_cost_cents"] == 10 * 600 * 4
    from standfast.cross_hire_reports import cross_hire_overdue_report

    assert cross_hire_overdue_report(db, as_of=date(2026, 2, 23)) == []
    return_cross_hire(
        db, actor=actor, order_id=order["id"], quantity=10, returned_on=date(2026, 3, 2)
    )
    with pytest.raises(StateError):
        extend_cross_hire(
            db,
            actor=actor,
            order_id=order["id"],
            new_period_to=date(2026, 3, 16),
            reason="too late",
        )
