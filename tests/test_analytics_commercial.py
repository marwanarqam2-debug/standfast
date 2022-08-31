"""Commercial analytics: profitability, funnel, overdue trends, stock value."""

from __future__ import annotations

from datetime import date

from tests.test_analytics_revenue import JAN, MAR, seed

from standfast.analytics.commercial import (
    component_profitability,
    overdue_trends,
    quote_funnel_by_month,
    stock_value_report,
)
from standfast.quote_conversion import convert_quote
from standfast.quote_lifecycle import accept_quote, reject_quote, send_quote
from standfast.quotes import add_quote_line, create_quote
from standfast.store import Database
from standfast.workshop import raise_repair_order, start_repair_order
from standfast.workshop_completion import complete_repair_order
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard


def test_component_profitability(db: Database, actor: str) -> None:
    seed(db, actor)
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 5 WHERE sku = 'BOARD-225'")
    order = raise_repair_order(
        db,
        actor=actor,
        sku="BOARD-225",
        quantity=5,
        fault_description="split",
        labour_rate_cents_per_hour=6000,
        raised_on=date(2026, 2, 1),
    )
    start_repair_order(
        db, actor=actor, repair_order_id=int(order["id"]), started_on=date(2026, 2, 2)
    )
    complete_repair_order(
        db,
        actor=actor,
        repair_order_id=int(order["id"]),
        completed_on=date(2026, 2, 3),
        labour_minutes=60,
    )
    report = component_profitability(db, date_from=JAN, date_to=MAR)
    by_sku = {row["sku"]: row for row in report["components"]}
    board = by_sku["BOARD-225"]
    assert board["hire_cents"] == 2400
    assert board["repair_cost_cents"] == 6000  # 60 min at 6000/hr
    assert board["margin_over_repair_cents"] == -3600
    assert by_sku["TUBE-48"]["margin_over_repair_cents"] == 2000
    assert report["revenue_cents"] == 4400  # manual/transport not component revenue


def _quote(db: Database, actor: str, customer_id: int) -> int:
    quote = create_quote(
        db,
        actor=actor,
        customer_id=customer_id,
        valid_until=date(2026, 2, 28),
        hire_start_date=date(2026, 3, 2),
        hire_end_date=date(2026, 3, 16),
    )
    add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="BOARD-225", quantity=10)
    return int(quote["id"])


def test_quote_funnel_by_month(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    converted = _quote(db, actor, ids["acme"])
    send_quote(db, actor=actor, quote_id=converted, sent_on=date(2026, 1, 10))
    accept_quote(db, actor=actor, quote_id=converted, accepted_on=date(2026, 1, 15))
    convert_quote(db, actor=actor, quote_id=converted, converted_on=date(2026, 1, 16))
    rejected = _quote(db, actor, ids["beta"])
    send_quote(db, actor=actor, quote_id=rejected, sent_on=date(2026, 1, 12))
    reject_quote(db, actor=actor, quote_id=rejected, rejected_on=date(2026, 1, 20))
    open_quote = _quote(db, actor, ids["acme"])
    send_quote(db, actor=actor, quote_id=open_quote, sent_on=date(2026, 2, 5))
    report = quote_funnel_by_month(db, date_from=JAN, date_to=MAR)
    months = {row["month"]: row for row in report["months"]}
    january = months["2026-01"]
    assert january["sent"] == 2 and january["accepted"] == 1
    assert january["converted"] == 1 and january["rejected"] == 1
    assert january["conversion_basis_points"] == 5000
    assert january["quoted_cents"] == 2 * 10 * 2 * 120
    assert months["2026-02"]["open"] == 1
    assert months["2026-03"]["sent"] == 0


def test_overdue_trends_at_month_end(db: Database, actor: str) -> None:
    seed(db, actor)
    # Acme invoice issued Jan 20, terms 30 -> due Feb 19, balance 2280
    # after Feb 10 payment. Hire expected back Jan 19, still on hire.
    report = overdue_trends(db, date_from=JAN, date_to=MAR)
    months = {row["month"]: row for row in report["months"]}
    assert months["2026-01"]["overdue_invoices"] == 0  # not yet due
    assert months["2026-01"]["overdue_hires"] == 1
    assert months["2026-01"]["overdue_hire_units"] == 30
    assert months["2026-02"]["overdue_invoices"] == 1
    assert months["2026-02"]["overdue_balance_cents"] == 2280
    assert months["2026-03"]["overdue_balance_cents"] == 2280


def test_stock_value_by_pool_and_location(db: Database, actor: str) -> None:
    seed(db, actor)
    yard = create_yard(db, actor=actor, name="North")
    location = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=500
    )
    # Boards: 100 owned, 10 on hire, so 90 expected in yards.
    put_away(db, actor=actor, sku="BOARD-225", location_id=int(location["id"]), quantity=90)
    report = stock_value_report(db)
    assert report["owned_value_cents"] == 100 * 2000 + 200 * 3000
    assert report["on_hire_value_cents"] == 10 * 2000 + 20 * 3000
    located = {row["condition_pool"]: row for row in report["located"]}
    assert located["serviceable"]["quantity"] == 90
    assert located["serviceable"]["value_cents"] == 90 * 2000
    assert report["locations"][0]["location_code"] == "A1"
    assert report["locations"][0]["value_cents"] == 180000
    # Couplers: 200 owned, 20 on hire, none located -> 180 unlocated.
    assert report["unlocated_serviceable_value_cents"] == 180 * 3000
    assert report["unlocated_damaged_value_cents"] == 0
