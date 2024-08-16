from __future__ import annotations
import sys

from datetime import date

import pytest

from standfast.asset_reports import book_value_report
from standfast.assets import (
    create_asset,
    dispose_asset,
    get_asset,
    list_assets,
    run_depreciation,
)
from standfast.catalogue import create_component
from standfast.errors import StateError, ValidationError
from standfast.store import Database


def make(db: Database, actor: str, **kwargs) -> int:
    defaults = {
        "kind": "equipment",
        "name": "Forklift",
        "acquired_on": date(2026, 1, 15),
        "cost_cents": 120_000,
        "residual_cents": 12_000,
        "life_months": 12,
    }
    defaults.update(kwargs)
    asset = create_asset(db, actor=actor, **defaults)
    return int(asset["id"])


def test_create_and_schedule(db: Database, actor: str) -> None:
    asset_id = make(db, actor)
    asset = get_asset(db, asset_id)
    assert asset["reference"] == "FA-000001"
    assert asset["book_value_cents"] == 120_000
    assert asset["schedule"][0]["period_month"] == "2026-02"
    assert asset["schedule"][0]["amount_cents"] == 9_000
    assert len(list_assets(db, status="in_service")) == 1


def test_create_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        make(db, actor, residual_cents=999_999)
    with pytest.raises(ValidationError):
        make(db, actor, method="reducing_balance")
    with pytest.raises(ValidationError):
        make(db, actor, reducing_balance_bp=2000)
    with pytest.raises(ValidationError):
        make(db, actor, kind="vehicle")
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
    asset_id = make(
        db,
        actor,
        kind="component_batch",
        name="500 tubes",
        component_sku="TUBE-1",
        quantity=500,
    )
    assert get_asset(db, asset_id)["component_sku"] == "TUBE-1"


def test_monthly_run_idempotent(db: Database, actor: str) -> None:
    asset_id = make(db, actor)
    run = run_depreciation(db, actor=actor, period="2026-02")
    assert run["posted_count"] == 1
    assert run["posted_total_cents"] == 9_000
    again = run_depreciation(db, actor=actor, period="2026-02")
    assert again["posted_count"] == 0
    assert again["skipped_already_posted"] == 1
    early = run_depreciation(db, actor=actor, period="2026-01")
    assert early["skipped_outside_schedule"] == 1
    assert get_asset(db, asset_id)["book_value_cents"] == 111_000


def test_disposal_gain_loss_and_freeze(db: Database, actor: str) -> None:
    asset_id = make(db, actor)
    run_depreciation(db, actor=actor, period="2026-02")
    disposed = dispose_asset(
        db,
        actor=actor,
        asset_id=asset_id,
        disposed_on=date(2026, 3, 10),
        proceeds_cents=115_000,
        reason="sold to another yard",
    )
    assert disposed["disposal_gain_loss_cents"] == 4_000  # 115000 - 111000
    run = run_depreciation(db, actor=actor, period="2026-03")
    assert run["skipped_disposed"] == 1
    assert run["posted_count"] == 0
    with pytest.raises(StateError):
        dispose_asset(
            db,
            actor=actor,
            asset_id=asset_id,
            disposed_on=date(2026, 4, 1),
            proceeds_cents=1,
            reason="again",
        )


def test_book_value_report(db: Database, actor: str) -> None:
    make(db, actor)
    make(db, actor, name="Van", kind="other", cost_cents=60_000, residual_cents=0, life_months=6)
    run_depreciation(db, actor=actor, period="2026-02")
    report = book_value_report(db, as_of=date(2026, 2, 28))
    assert report["total_cost_cents"] == 180_000
    assert report["total_accumulated_cents"] == 9_000 + 10_000
    assert report["total_book_value_cents"] == 161_000
    before = book_value_report(db, as_of=date(2026, 1, 31))
    assert before["total_accumulated_cents"] == 0


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_register_export_csv(db: Database, actor: str, tmp_path) -> None:
    from standfast.asset_reports import export_register_csv
    from standfast.errors import ConflictError

    make(db, actor, name="=SUM(A1:A2)")
    run_depreciation(db, actor=actor, period="2026-02")
    path = tmp_path / "register.csv"
    result = export_register_csv(db, actor=actor, path=str(path), as_of=date(2026, 2, 28))
    assert result["asset_count"] == 1
    text = path.read_text()
    assert "'=SUM(A1:A2)" in text  # formula guard
    assert "111000" in text
    assert oct(path.stat().st_mode)[-3:] == "600"
    with pytest.raises(ConflictError):
        export_register_csv(db, actor=actor, path=str(path), as_of=date(2026, 2, 28))


def test_depreciation_by_month_and_forecast(db: Database, actor: str) -> None:
    from standfast.asset_reports import depreciation_by_month, depreciation_forecast

    make(db, actor)
    run_depreciation(db, actor=actor, period="2026-02")
    rows = depreciation_by_month(db, year=2026)
    assert len(rows) == 12
    assert rows[1] == {"period_month": "2026-02", "total_cents": 9_000, "entries": 1}
    assert rows[0]["total_cents"] == 0
    forecast = depreciation_forecast(db, from_period="2026-02", months=3)
    # February already posted: scheduled ahead excludes it.
    assert [row["scheduled_cents"] for row in forecast] == [0, 9_000, 9_000]


def test_capitalise_from_receipt(db: Database, actor: str) -> None:
    from standfast.assets import capitalise_from_receipt
    from standfast.catalogue import create_component
    from standfast.errors import ConflictError
    from standfast.goods_receipts import receive_purchase_order
    from standfast.purchasing import (
        add_purchase_order_line,
        create_purchase_order,
        send_purchase_order,
    )
    from standfast.suppliers import create_supplier, set_supplier_price

    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=0,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    supplier = create_supplier(db, actor=actor, name="SteelCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        sku="TUBE-1",
        unit_price_cents=900,
        lead_days=7,
    )
    order = create_purchase_order(db, actor=actor, supplier_id=int(supplier["id"]))
    add_purchase_order_line(
        db, actor=actor, purchase_order_id=int(order["id"]), sku="TUBE-1", quantity=100
    )
    send_purchase_order(
        db, actor=actor, purchase_order_id=int(order["id"]), sent_on=date(2026, 1, 5)
    )
    receipt = receive_purchase_order(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        lines=[("TUBE-1", 100)],
        received_on=date(2026, 1, 12),
    )
    asset = capitalise_from_receipt(
        db, actor=actor, receipt_id=int(receipt["id"]), sku="TUBE-1", life_months=120
    )
    assert asset["cost_cents"] == 90_000
    assert asset["quantity"] == 100
    assert asset["acquired_on"] == "2026-01-12"
    with pytest.raises(ConflictError):
        capitalise_from_receipt(
            db, actor=actor, receipt_id=int(receipt["id"]), sku="TUBE-1", life_months=120
        )


def test_depreciation_catch_up_range(db: Database, actor: str) -> None:
    from standfast.assets import run_depreciation_range

    make(db, actor)
    result = run_depreciation_range(db, actor=actor, from_period="2026-02", to_period="2026-04")
    assert result["months"] == 3
    assert result["posted"] == 3
    assert result["total_cents"] == 27_000
    again = run_depreciation_range(db, actor=actor, from_period="2026-02", to_period="2026-04")
    assert again["posted"] == 0
    with pytest.raises(ValidationError):
        run_depreciation_range(db, actor=actor, from_period="2026-04", to_period="2026-02")


def test_disposal_report(db: Database, actor: str) -> None:
    from standfast.asset_reports import disposal_report

    asset_id = make(db, actor)
    run_depreciation(db, actor=actor, period="2026-02")
    dispose_asset(
        db,
        actor=actor,
        asset_id=asset_id,
        disposed_on=date(2026, 3, 1),
        proceeds_cents=100_000,
        reason="sold",
    )
    report = disposal_report(db, year=2026)
    assert report["count"] == 1
    assert report["proceeds_cents"] == 100_000
    # Book value after one month: 120,000 - 9,000 = 111,000.
    assert report["gain_loss_cents"] == -11_000
    assert disposal_report(db, year=2025)["count"] == 0
