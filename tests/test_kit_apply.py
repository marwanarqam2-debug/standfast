"""Applying kits to hires/quotes and return completeness."""

from __future__ import annotations

from datetime import date

from tests.test_kits import _seed

from standfast.catalogue import create_customer
from standfast.hires import create_hire, get_hire, reserve_hire
from standfast.kit_apply import (
    apply_kit_to_hire,
    apply_kit_to_quote,
    kit_price_preview,
    kit_return_completeness,
    kit_usage,
    remove_kit_from_hire,
)
from standfast.kit_reports import kit_availability
from standfast.quotes import create_quote, get_quote
from standfast.store import Database


def _hire(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        start_date=date(2027, 1, 4),
        expected_end_date=date(2027, 1, 18),
    )
    return int(hire["id"])


def test_apply_kit_to_hire_explodes_with_discount(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    hire_id = _hire(db, actor)
    result = apply_kit_to_hire(db, actor=actor, hire_id=hire_id, kit_id=kit_id, kit_quantity=2)
    lines = {line["sku"]: line for line in result["lines"]}
    assert lines["TUBE-3"]["quantity"] == 16
    # 10% kit discount off resolved rates: 100->90, 50->45, 80->72.
    assert lines["TUBE-3"]["weekly_rate_cents"] == 90
    assert lines["CPLR-RA"]["weekly_rate_cents"] == 45
    assert lines["BD-13"]["weekly_rate_cents"] == 72
    assert result["kit_applications"][0]["kit_quantity"] == 2
    reserve_hire(db, actor=actor, hire_id=hire_id)
    assert kit_availability(db, kit_id)["available_kits"] == 0


def test_apply_kit_to_quote_explodes(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    quote = create_quote(
        db,
        actor=actor,
        customer_id=customer["id"],
        hire_start_date=date(2027, 1, 4),
        hire_end_date=date(2027, 1, 18),
        valid_until=date(2027, 1, 1),
    )
    result = apply_kit_to_quote(
        db, actor=actor, quote_id=quote["id"], kit_id=kit_id, kit_quantity=1
    )
    amounts = {line["sku"]: line["amount_cents"] for line in result["lines"]}
    # 2 weeks: TUBE 8*2*90, CPLR 16*2*45, BD 6*2*72.
    assert amounts == {"TUBE-3": 1440, "CPLR-RA": 1440, "BD-13": 864}
    assert result["subtotal_cents"] == 3744


def test_kit_return_completeness(db: Database, actor: str) -> None:
    from standfast.hire_returns import return_items
    from standfast.hires import dispatch_hire

    kit_id = _seed(db, actor)
    hire_id = _hire(db, actor)
    apply_kit_to_hire(db, actor=actor, hire_id=hire_id, kit_id=kit_id, kit_quantity=1)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    before = kit_return_completeness(db, hire_id)
    assert before["complete"] is False
    assert before["outstanding_units"] == 30
    return_items(db, actor=actor, hire_id=hire_id, sku="TUBE-3", returned=8)
    return_items(db, actor=actor, hire_id=hire_id, sku="CPLR-RA", returned=15, damaged=1)
    mid = kit_return_completeness(db, hire_id)
    assert mid["outstanding_units"] == 6
    return_items(db, actor=actor, hire_id=hire_id, sku="BD-13", returned=5, lost=1)
    after = kit_return_completeness(db, hire_id)
    assert after["complete"] is True
    assert after["damaged_units"] == 1
    assert after["lost_units"] == 1


def test_kit_price_preview_and_usage(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    customer_id = create_customer(db, actor=actor, name="Acme")["id"]
    preview = kit_price_preview(
        db,
        kit_id=kit_id,
        customer_id=customer_id,
        on_date=date(2027, 1, 4),
        weeks=2,
        kit_quantity=1,
    )
    # 10% kit discount on TUBE 8x100, CPLR 16x50, BD 6x80 per week.
    assert preview["undiscounted_cents"] == (800 + 800 + 480) * 2
    assert preview["total_cents"] == (720 + 720 + 432) * 2
    assert preview["saving_cents"] == 416
    usage = kit_usage(db)
    assert usage[0]["code"] == "TOWER-6"
    assert usage[0]["hire_kits"] == 0


def test_remove_kit_from_draft_hire(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    hire_id = _hire(db, actor)
    applied = apply_kit_to_hire(db, actor=actor, hire_id=hire_id, kit_id=kit_id, kit_quantity=2)
    application_id = applied["kit_applications"][0]["id"]
    result = remove_kit_from_hire(db, actor=actor, hire_id=hire_id, application_id=application_id)
    assert result["lines"] == []
    assert result["kit_applications"] == []


def test_hire_show_lists_kit_applications(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    hire_id = _hire(db, actor)
    assert get_hire(db, hire_id)["kit_applications"] == []
    apply_kit_to_hire(db, actor=actor, hire_id=hire_id, kit_id=kit_id, kit_quantity=1)
    shown = get_hire(db, hire_id)
    assert shown["kit_applications"][0]["kit_code"] == "TOWER-6"


def test_quote_show_lists_kit_applications(db: Database, actor: str) -> None:
    kit_id = _seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    quote = create_quote(
        db,
        actor=actor,
        customer_id=customer["id"],
        valid_until=date(2027, 2, 1),
        hire_start_date=date(2027, 2, 8),
        hire_end_date=date(2027, 2, 22),
    )
    apply_kit_to_quote(db, actor=actor, quote_id=quote["id"], kit_id=kit_id, kit_quantity=1)
    shown = get_quote(db, quote["id"])
    assert shown["kit_applications"][0]["kit_code"] == "TOWER-6"
