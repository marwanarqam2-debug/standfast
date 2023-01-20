from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ValidationError
from standfast.forecast_reports import backtest, purchase_recommendations, stock_out_risk
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price

AS_OF = date(2026, 3, 2)


def seed(
    db: Database,
    actor: str,
    *,
    stock: int = 25,
    reorder_point: int = 0,
    start: date = date(2026, 1, 5),
) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=stock,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
        reorder_point=reorder_point,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=start,
        expected_end_date=date(2026, 3, 30),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=20)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(customer["id"])


def test_stock_out_risk_none_at_eighty_percent(db: Database, actor: str) -> None:
    seed(db, actor, stock=25)
    rows = stock_out_risk(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8)
    assert len(rows) == 1
    assert rows[0]["forecast_peak_units"] == "20.0000"
    assert rows[0]["fleet_units"] == 25
    assert rows[0]["shortfall_quantity"] == 0
    assert rows[0]["risk"] == "none"  # 20 is exactly 80% of 25, not over


def test_forecast_exceeding_fleet_recommends_purchase(db: Database, actor: str) -> None:
    customer_id = seed(db, actor, stock=60)
    # Recent demand jumps to 60/week; level 60 plus positive trend
    # forecasts a peak above the 60-unit fleet.
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 23),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=40)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    supplier = create_supplier(db, actor=actor, name="SteelCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-1",
        unit_price_cents=900,
        lead_days=70,
        minimum_order_quantity=50,
    )
    risk = stock_out_risk(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8, window=4)
    assert risk[0]["risk"] == "high"
    assert risk[0]["shortfall_quantity"] > 0
    rows = purchase_recommendations(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8, window=4)
    assert len(rows) == 1
    assert rows[0]["suggested_quantity"] == 50  # minimum order rounds up
    assert rows[0]["estimated_cost_cents"] == 45_000
    assert rows[0]["order_by"] == AS_OF.isoformat()  # lead time exceeds horizon


def test_reorder_point_drives_recommendation_without_supplier(db: Database, actor: str) -> None:
    seed(db, actor, stock=25, reorder_point=30)
    rows = purchase_recommendations(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8)
    assert len(rows) == 1
    assert rows[0]["needed_quantity"] == 25  # available 5 + on order 0 vs point 30
    assert rows[0]["supplier_name"] is None
    assert rows[0]["estimated_cost_cents"] is None
    assert rows[0]["order_by"] is None
    assert rows[0]["risk"] == "medium"


def test_no_recommendation_when_covered(db: Database, actor: str) -> None:
    seed(db, actor, stock=100)
    assert purchase_recommendations(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8) == []


def test_backtest_scores(db: Database, actor: str) -> None:
    seed(db, actor, stock=100, start=date(2025, 12, 1))
    result = backtest(db, sku="TUBE-1", as_of=AS_OF, holdout_weeks=4, history_weeks=12)
    assert result["train_weeks"] == 8
    assert result["mape_scored_weeks"] == 4
    assert result["mape_basis_points"] == 0
    assert result["bias_units"] == "0.0000"
    assert result["interval_coverage_basis_points"] == 10_000
    with pytest.raises(ValidationError):
        backtest(db, sku="TUBE-1", as_of=AS_OF, holdout_weeks=8, history_weeks=8)


def test_forecast_summary_by_category(db: Database, actor: str) -> None:
    from standfast.forecast_reports import forecast_summary

    seed(db, actor, stock=100)
    summary = forecast_summary(db, as_of=AS_OF, horizon_weeks=4, history_weeks=8)
    assert summary["high_risk_count"] == 0
    assert summary["categories"][0]["category"] == "tube"
    assert summary["categories"][0]["forecast_peak_units_ceil"] == 20
    assert summary["components"][0]["sku"] == "TUBE-1"
