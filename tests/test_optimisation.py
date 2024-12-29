"""Stock optimisation: exact safety stock, capital and apply."""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.optimisation import (
    apply_run,
    archive_run,
    cycle_stock,
    demand_stats,
    get_run,
    list_runs,
    run_optimisation,
    safety_stock,
    service_z,
)
from standfast.optimisation_reports import capital_by_supplier, exposed_lines, run_summary
from standfast.purchasing import get_purchase_order
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_price

AS_OF = date(2026, 3, 2)  # a Monday


def seed(db: Database, actor: str, *, stock: int = 10, with_supplier: bool = True) -> None:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=100_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=stock,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=AS_OF - timedelta(weeks=10),
        expected_end_date=AS_OF + timedelta(weeks=10),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    if with_supplier:
        supplier = create_supplier(db, actor=actor, name="SteelCo")
        set_supplier_price(
            db,
            actor=actor,
            supplier_id=int(supplier["id"]),
            sku="TUBE-1",
            unit_price_cents=4000,
            lead_days=14,
            minimum_order_quantity=5,
        )


def test_service_z_table_and_interpolation() -> None:
    assert service_z(5000) == 0
    assert service_z(9500) == Fraction(1645, 1000)
    assert service_z(9250) == Fraction(1282 + 1645, 2000)
    with pytest.raises(ValidationError) as raised:
        service_z(4999)
    assert raised.value.code == "optimisation_service_level_invalid"
    with pytest.raises(ValidationError):
        service_z(10000)


def test_demand_stats_exact() -> None:
    mean, variance = demand_stats([0, 10, 0, 10])
    assert mean == Fraction(5)
    assert variance == Fraction(25)
    mean, variance = demand_stats([3, 3, 3])
    assert mean == Fraction(3)
    assert variance == 0
    with pytest.raises(ValidationError):
        demand_stats([])


def test_safety_and_cycle_stock_exact() -> None:
    # sigma 5, z 1.645, lead 2 weeks: ceil(1.645*5*sqrt(2)) = ceil(11.63) = 12
    assert safety_stock(Fraction(5), Fraction(25), lead_days=14, z=service_z(9500)) == 12
    assert safety_stock(Fraction(5), Fraction(25), lead_days=0, z=service_z(9500)) == 0
    assert safety_stock(Fraction(5), Fraction(0), lead_days=14, z=service_z(9500)) == 0
    assert safety_stock(Fraction(5), Fraction(25), lead_days=14, z=Fraction(0)) == 0
    # mean 10, lead+review 21 days = 3 weeks -> 30 exactly
    assert cycle_stock(Fraction(10), lead_days=14, review_days=7) == 30
    # mean 1/3, one week -> ceil(1/3) = 1
    assert cycle_stock(Fraction(1, 3), lead_days=7, review_days=0) == 1


def test_run_constant_demand_no_safety_stock(db: Database, actor: str) -> None:
    seed(db, actor)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8)
    assert run["reference"] == "OPT-000001"
    assert run["status"] == "draft"
    (line,) = run["lines"]
    assert line["mean_weekly_demand"] == "10"
    assert line["demand_variance"] == "0"
    assert line["safety_stock"] == 0
    # lead 14 + review 7 = 3 weeks at 10/week
    assert line["cycle_stock"] == 30
    assert line["recommended_fleet"] == 30
    assert line["available"] == 0
    assert line["position"] == 0
    assert line["reorder_quantity"] == 30  # MOQ 5 divides 30
    assert line["unit_cost_cents"] == 4000
    assert line["cost_source"] == "supplier"
    assert line["capital_cents"] == 120_000
    assert run["total_capital_cents"] == 120_000
    assert any("not an order" in text for text in run["assumptions"])


def test_run_moq_rounds_up(db: Database, actor: str) -> None:
    seed(db, actor, stock=38)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8)
    (line,) = run["lines"]
    # position 28 available, recommended 30, shortfall 2 -> MOQ 5
    assert line["position"] == 28
    assert line["reorder_quantity"] == 5
    assert line["capital_cents"] == 20_000


def test_run_without_supplier_uses_replacement_cost(db: Database, actor: str) -> None:
    seed(db, actor, with_supplier=False)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8, default_lead_days=7)
    (line,) = run["lines"]
    assert line["lead_source"] == "run_default"
    assert line["lead_days"] == 7
    assert line["cost_source"] == "replacement"
    assert line["unit_cost_cents"] == 5000
    # lead 7 + review 7 = 2 weeks at 10/week, position 0
    assert line["reorder_quantity"] == 20
    assert line["capital_cents"] == 100_000


def test_apply_creates_draft_orders_once(db: Database, actor: str) -> None:
    seed(db, actor)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8)
    applied = apply_run(db, actor=actor, run_id=int(run["id"]))
    assert applied["status"] == "applied"
    assert applied["unplaced_lines"] == []
    (order,) = applied["purchase_orders"]
    purchase = get_purchase_order(db, int(order["purchase_order_id"]))
    assert purchase["status"] == "draft"
    assert purchase["subtotal_cents"] == 120_000
    shown = get_run(db, int(run["id"]))
    assert shown["lines"][0]["purchase_order_id"] == order["purchase_order_id"]
    with pytest.raises(StateError):
        apply_run(db, actor=actor, run_id=int(run["id"]))


def test_apply_reports_unplaced_lines(db: Database, actor: str) -> None:
    seed(db, actor, with_supplier=False)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8)
    applied = apply_run(db, actor=actor, run_id=int(run["id"]))
    assert applied["purchase_orders"] == []
    assert applied["unplaced_lines"] == [{"sku": "TUBE-1", "reorder_quantity": 30}]


def test_archive_list_and_reports(db: Database, actor: str) -> None:
    seed(db, actor)
    run = run_optimisation(db, actor=actor, as_of=AS_OF, history_weeks=8)
    run_id = int(run["id"])
    summary = run_summary(db, run_id)
    assert summary["reorder_units"] == 30
    assert summary["supplier_priced_capital_cents"] == 120_000
    assert summary["replacement_priced_capital_cents"] == 0
    capital = capital_by_supplier(db, run_id)
    assert capital["suppliers"][0]["supplier_name"] == "SteelCo"
    assert exposed_lines(db, run_id)["exposed_count"] == 0
    assert [row["id"] for row in list_runs(db, status="draft")] == [run_id]
    archived = archive_run(db, actor=actor, run_id=run_id)
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        archive_run(db, actor=actor, run_id=run_id)
    with pytest.raises(NotFoundError):
        get_run(db, 999)


def test_run_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        run_optimisation(db, actor=actor, as_of=AS_OF, service_level_bp=100)
    with pytest.raises(ValidationError):
        run_optimisation(db, actor=actor, as_of=AS_OF, review_days=91)
    with pytest.raises(ValidationError):
        run_optimisation(db, actor=actor, as_of=AS_OF, default_lead_days=366)
    with pytest.raises(ValidationError):
        run_optimisation(db, actor="", as_of=AS_OF)
