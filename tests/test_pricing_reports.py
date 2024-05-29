from __future__ import annotations

import pytest

from standfast.catalogue import create_component, get_component
from standfast.errors import ConflictError, ValidationError
from standfast.pricing import (
    create_price_list,
    price_history,
    set_price_list_item,
    set_price_list_status,
)
from standfast.pricing_reports import adjusted_rate, bulk_adjust_rates, margin_report
from standfast.store import Database


def seed(db: Database, actor: str) -> int:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=10,
        weekly_hire_rate_cents=105,
        replacement_cost_cents=0,
    )
    price_list = create_price_list(db, actor=actor, name="Trade")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=800,
    )
    return int(price_list["id"])


def test_adjusted_rate_rounding_and_range() -> None:
    assert adjusted_rate(1000, 500) == 1050
    assert adjusted_rate(105, 5000) == 158  # 157.5 half up
    assert adjusted_rate(1000, -10000) == 0
    with pytest.raises(ValidationError):
        adjusted_rate(1000, -10001)


def test_bulk_adjust_dry_run_then_apply(db: Database, actor: str) -> None:
    price_list_id = seed(db, actor)
    preview = bulk_adjust_rates(
        db, actor=actor, change_basis_points=1000, price_list_id=price_list_id, dry_run=True
    )
    assert preview["changes"] == [{"sku": "TUBE-48", "old_rate_cents": 800, "new_rate_cents": 880}]
    assert len(price_history(db, price_list_id=price_list_id)) == 1  # only the set
    applied = bulk_adjust_rates(
        db,
        actor=actor,
        change_basis_points=1000,
        price_list_id=price_list_id,
        reason="2027 uplift",
    )
    assert applied["changed_count"] == 1
    history = price_history(db, price_list_id=price_list_id)
    assert history[-1]["reason"] == "2027 uplift"
    assert (history[-1]["old_rate_cents"], history[-1]["new_rate_cents"]) == (800, 880)


def test_bulk_adjust_standard_rates(db: Database, actor: str) -> None:
    seed(db, actor)
    result = bulk_adjust_rates(db, actor=actor, change_basis_points=-1000)
    changes = {c["sku"]: c for c in result["changes"]}
    assert changes["TUBE-48"]["new_rate_cents"] == 900
    assert changes["BOARD-225"]["new_rate_cents"] == 95  # 94.5 half up
    assert get_component(db, "TUBE-48")["weekly_hire_rate_cents"] == 900
    assert price_history(db, sku="TUBE-48")[-1]["price_list_id"] is None


def test_bulk_adjust_archived_refused(db: Database, actor: str) -> None:
    price_list_id = seed(db, actor)
    set_price_list_status(db, actor=actor, price_list_id=price_list_id, status="archived")
    with pytest.raises(ConflictError):
        bulk_adjust_rates(db, actor=actor, change_basis_points=100, price_list_id=price_list_id)


def test_margin_report(db: Database, actor: str) -> None:
    price_list_id = seed(db, actor)
    report = margin_report(db, price_list_id=price_list_id)
    rows = {c["sku"]: c for c in report["components"]}
    assert rows["TUBE-48"]["rate_source"] == "price_list"
    assert rows["TUBE-48"]["payback_weeks"] == 7  # ceil(5000/800)
    assert rows["BOARD-225"]["rate_source"] == "standard"
    assert rows["BOARD-225"]["payback_weeks"] == 0
    standard = margin_report(db)
    assert {c["sku"]: c for c in standard["components"]}["TUBE-48"]["payback_weeks"] == 5


def test_customer_tier_report_and_metrics(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.analytics.metrics import collect_metrics
    from standfast.catalogue import create_customer
    from standfast.notification_templates import (
        install_default_templates,
    )
    from standfast.pricing import set_customer_pricing
    from standfast.pricing_reports import customer_tier_report

    price_list_id = seed(db, actor)
    acme = create_customer(db, actor=actor, name="Acme")
    create_customer(db, actor=actor, name="Beta")
    set_customer_pricing(
        db,
        actor=actor,
        customer_id=int(acme["id"]),
        pricing_tier="trade",
        discount_basis_points=1000,
        price_list_id=price_list_id,
    )
    report = customer_tier_report(db)
    tiers = {row["tier"]: row for row in report["tiers"]}
    assert tiers["trade"]["customers"] == 1
    assert tiers["trade"]["discounted"] == 1
    assert tiers["standard"]["customers"] == 1
    install_default_templates(db, actor=actor)
    metrics = collect_metrics(db, as_of=date(2026, 1, 5))
    assert metrics["pricing"]["total"] == 1
    assert metrics["pricing"]["customers_on_list"] == 1
    assert metrics["notifications"]["active_templates"] == 20
    assert metrics["notifications"]["by_status"]["queued"] == 0
