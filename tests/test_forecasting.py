from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import NotFoundError, ValidationError
from standfast.forecasting import demand_history, forecast_component, week_start
from standfast.hires import add_line, cancel_hire, create_hire, reserve_hire
from standfast.store import Database

AS_OF = date(2026, 3, 2)  # a Monday


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=500,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    return int(customer["id"])


def hire_out(
    db: Database, actor: str, customer_id: int, start: date, weeks: int, quantity: int
) -> int:
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=start,
        expected_end_date=start + timedelta(weeks=weeks),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=quantity)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def test_week_start_is_monday() -> None:
    assert week_start(date(2026, 3, 4)) == date(2026, 3, 2)
    assert week_start(date(2026, 3, 2)) == date(2026, 3, 2)


def test_demand_history_units_out_zero_filled(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    # 10 units out for the two weeks starting 2026-02-02.
    hire_out(db, actor, customer_id, date(2026, 2, 2), 2, 10)
    # A cancelled hire and a draft promise nothing.
    cancelled = hire_out(db, actor, customer_id, date(2026, 2, 2), 2, 7)
    cancel_hire(db, actor=actor, hire_id=cancelled)
    draft = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
    )
    add_line(db, actor=actor, hire_id=int(draft["id"]), sku="TUBE-1", quantity=5)
    history = demand_history(db, sku="TUBE-1", as_of=AS_OF, weeks=6)
    units = [row["units_out"] for row in history["weeks"]]
    starts = [row["week_start"] for row in history["weeks"]]
    assert starts[0] == "2026-01-19"
    assert starts[-1] == "2026-02-23"  # last complete week, not current
    assert units == [0, 0, 10, 10, 10, 0]


def test_forecast_component_renders_exact_strings(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    hire_out(db, actor, customer_id, date(2026, 1, 5), 8, 20)
    result = forecast_component(
        db, sku="TUBE-1", as_of=AS_OF, horizon_weeks=2, history_weeks=8, window=4
    )
    assert result["available"] == 480
    assert result["level_units"] == "20.0000"
    assert result["trend_units_per_week"] == "0.0000"
    assert [row["week_start"] for row in result["weeks"]] == ["2026-03-02", "2026-03-09"]
    assert result["weeks"][0]["forecast_units_ceil"] == 20


def test_forecast_unknown_sku_and_short_history(db: Database, actor: str) -> None:
    seed(db, actor)
    with pytest.raises(NotFoundError):
        demand_history(db, sku="NOPE-1", as_of=AS_OF)
    with pytest.raises(ValidationError):
        forecast_component(db, sku="TUBE-1", as_of=AS_OF, history_weeks=3)
    with pytest.raises(ValidationError):
        demand_history(db, sku="TUBE-1", as_of=AS_OF, weeks=0)
