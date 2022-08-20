"""Revenue analytics against a seeded two-customer scenario."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.revenue import (
    cash_collection_by_month,
    revenue_by_category,
    revenue_by_customer,
    revenue_by_month,
)
from standfast.catalogue import create_component, create_customer
from standfast.errors import ValidationError
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.payments import record_payment
from standfast.store import Database

JAN = date(2026, 1, 1)
MAR = date(2026, 3, 31)


def seed(db: Database, actor: str) -> dict[str, int]:
    acme = create_customer(db, actor=actor, name="Acme", payment_terms_days=30)
    beta = create_customer(db, actor=actor, name="Beta", payment_terms_days=14)
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=100,
        weekly_hire_rate_cents=120,
        replacement_cost_cents=2000,
    )
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=200,
        weekly_hire_rate_cents=50,
        replacement_cost_cents=3000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(acme["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
        deposit_cents=1000,
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="BOARD-225", quantity=10)
    add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=20)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    # 2 weeks: boards 10*2*120=2400, tubes 20*2*50=2000, subtotal 4400,
    # tax 20% = 880, deposit 1000 applied, total 4280.
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id, tax_rate_basis_points=2000)
    issue_invoice(db, actor=actor, invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 20))
    record_payment(
        db, actor=actor, invoice_id=int(invoice["id"]), amount_cents=2000, paid_on=date(2026, 2, 10)
    )
    # Beta manual invoice in February with a transport line, no tax.
    manual = create_invoice(db, actor=actor, customer_id=int(beta["id"]))
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(manual["id"]),
        description="Erection labour",
        quantity=1,
        unit_price_cents=5000,
    )
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(manual["id"]),
        kind="transport",
        description="Delivery",
        quantity=1,
        unit_price_cents=6500,
    )
    issue_invoice(db, actor=actor, invoice_id=int(manual["id"]), issued_on=date(2026, 2, 3))
    record_payment(
        db, actor=actor, invoice_id=int(manual["id"]), amount_cents=11500, paid_on=date(2026, 2, 20)
    )
    # A draft in March must never count.
    draft = create_invoice(db, actor=actor, customer_id=int(acme["id"]))
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(draft["id"]),
        description="Not yet",
        quantity=1,
        unit_price_cents=9999,
    )
    return {"acme": int(acme["id"]), "beta": int(beta["id"]), "hire": hire_id}


def test_revenue_by_month_exact(db: Database, actor: str) -> None:
    seed(db, actor)
    report = revenue_by_month(db, date_from=JAN, date_to=MAR)
    months = {row["month"]: row for row in report["months"]}
    assert months["2026-01"]["revenue_cents"] == 4400
    assert months["2026-01"]["tax_cents"] == 880
    assert months["2026-01"]["total_cents"] == 4280
    assert months["2026-01"]["deposit_applied_cents"] == 1000
    assert months["2026-02"]["revenue_cents"] == 11500
    assert months["2026-03"]["revenue_cents"] == 0  # draft excluded, month filled
    assert report["revenue_cents"] == 15900
    assert report["invoice_count"] == 2


def test_revenue_by_customer_and_top_limit(db: Database, actor: str) -> None:
    seed(db, actor)
    report = revenue_by_customer(db, date_from=JAN, date_to=MAR)
    assert [row["customer_name"] for row in report["customers"]] == ["Beta", "Acme"]
    beta, acme = report["customers"]
    assert beta["revenue_cents"] == 11500
    assert acme["share_basis_points"] == round(4400 / 15900 * 10000)
    top = revenue_by_customer(db, date_from=JAN, date_to=MAR, limit=1)
    assert len(top["customers"]) == 1 and top["customer_count"] == 2
    assert top["revenue_cents"] == 15900
    with pytest.raises(ValidationError):
        revenue_by_customer(db, date_from=JAN, date_to=MAR, limit=0)


def test_revenue_by_category_reconciles(db: Database, actor: str) -> None:
    seed(db, actor)
    report = revenue_by_category(db, date_from=JAN, date_to=MAR)
    by_category = {row["category"]: row for row in report["categories"]}
    assert by_category["board"]["revenue_cents"] == 2400
    assert by_category["tube"]["hire_cents"] == 2000
    assert by_category["transport"]["revenue_cents"] == 6500
    assert by_category["manual"]["revenue_cents"] == 5000
    assert report["revenue_cents"] == 15900


def test_cash_collection_by_month(db: Database, actor: str) -> None:
    seed(db, actor)
    report = cash_collection_by_month(db, date_from=JAN, date_to=MAR)
    months = {row["month"]: row for row in report["months"]}
    assert months["2026-01"]["invoiced_cents"] == 4280
    assert months["2026-01"]["collected_cents"] == 0
    assert months["2026-01"]["outstanding_cents"] == 4280
    assert months["2026-02"]["invoiced_cents"] == 11500
    assert months["2026-02"]["collected_cents"] == 13500
    assert months["2026-02"]["outstanding_cents"] == 2280
    assert months["2026-03"]["outstanding_cents"] == 2280
    # Range starting mid-stream carries the opening balance.
    later = cash_collection_by_month(db, date_from=date(2026, 2, 1), date_to=MAR)
    assert later["months"][0]["outstanding_cents"] == 2280


def test_range_validation(db: Database) -> None:
    with pytest.raises(ValidationError):
        revenue_by_month(db, date_from=MAR, date_to=JAN)
