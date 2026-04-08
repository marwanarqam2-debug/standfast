from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import update_customer
from standfast.errors import ConflictError, ValidationError
from standfast.extension_reports import extension_ageing, extension_summary
from standfast.extensions import (
    apply_extension_request,
    approve_extension_request,
    get_extension_request,
    list_extension_requests,
    reject_extension_request,
)
from standfast.hires import get_hire, reserve_hire
from standfast.pricing import (
    create_price_list,
    set_customer_pricing,
    set_price_list_item,
    set_price_list_status,
)
from standfast.store import Database
from test_extensions import ask, seed


def test_credit_recheck_blocks_approval(db: Database, actor: str) -> None:
    # Two weeks at 10 x 1000c fits a 25000c limit; four weeks does not.
    hire_id = seed(db, actor, credit_limit_cents=25_000)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    request = ask(db, hire_id)
    assert request["credit_ok"] == 0
    with pytest.raises(ConflictError) as raised:
        approve_extension_request(
            db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
        )
    assert raised.value.code == "extension_credit_check_failed"
    assert get_extension_request(db, int(request["id"]), as_of=date(2026, 1, 13))["status"] == (
        "pending"
    )
    rejected = reject_extension_request(
        db,
        actor="lee",
        request_id=int(request["id"]),
        decided_on=date(2026, 1, 13),
        decision_reason="over credit limit",
    )
    assert rejected["credit_ok"] == 0


def test_credit_recheck_runs_again_at_apply(db: Database, actor: str) -> None:
    hire_id = seed(db, actor, credit_limit_cents=100_000)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    request = ask(db, hire_id)
    approve_extension_request(
        db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
    )
    customer_id = int(get_hire(db, hire_id)["customer_id"])
    update_customer(db, actor=actor, customer_id=customer_id, credit_limit_cents=25_000)
    with pytest.raises(ConflictError) as raised:
        apply_extension_request(
            db, actor="lee", request_id=int(request["id"]), applied_on=date(2026, 1, 14)
        )
    assert raised.value.code == "extension_credit_check_failed"
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-01-19"


def test_stock_recheck_names_shortfall(db: Database, actor: str) -> None:
    hire_id = seed(db, actor, stock_total=10)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 4 WHERE sku = 'TUBE-48'")
    request = ask(db, hire_id)
    assert request["stock_ok"] == 0
    with pytest.raises(ConflictError) as raised:
        approve_extension_request(
            db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
        )
    assert raised.value.code == "extension_stock_check_failed"
    assert "TUBE-48 short 4" in str(raised.value)


def test_stock_recheck_runs_again_at_apply(db: Database, actor: str) -> None:
    hire_id = seed(db, actor, stock_total=10)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    request = ask(db, hire_id)
    approve_extension_request(
        db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_lost = 1 WHERE sku = 'TUBE-48'")
    with pytest.raises(ConflictError) as raised:
        apply_extension_request(
            db, actor="lee", request_id=int(request["id"]), applied_on=date(2026, 1, 14)
        )
    assert raised.value.code == "extension_stock_check_failed"
    assert "TUBE-48 short 1" in str(raised.value)


def test_reresolved_rate_is_stated_not_substituted(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    customer_id = int(get_hire(db, hire_id)["customer_id"])
    price_list = create_price_list(db, actor=actor, name="Trade 2026")
    set_price_list_item(
        db,
        actor=actor,
        price_list_id=int(price_list["id"]),
        sku="TUBE-48",
        weekly_rate_cents=1200,
    )
    set_price_list_status(db, actor=actor, price_list_id=int(price_list["id"]), status="active")
    set_customer_pricing(
        db, actor=actor, customer_id=customer_id, price_list_id=int(price_list["id"])
    )
    request = ask(db, hire_id)
    assert request["weekly_total_cents"] == 10_000
    assert request["reresolved_weekly_total_cents"] == 12_000
    assert request["rate_variance_bp"] == 2000
    assert request["extension_charge_cents"] == 20_000


def test_reports_and_filters(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    empty = extension_summary(db, as_of=date(2026, 1, 12))
    assert empty["approval_rate_bp"] is None
    assert empty["counts"]["pending"] == 0

    request = ask(db, hire_id, expires_on=date(2026, 1, 20))
    ageing = extension_ageing(db, as_of=date(2026, 1, 21))
    assert [row["reference"] for row in ageing] == ["EXT-000001"]
    assert ageing[0]["derived_status"] == "expired"
    summary = extension_summary(db, as_of=date(2026, 1, 21))
    assert summary["counts"]["pending"] == 1
    assert summary["expired_pending"] == 1
    assert summary["pending_charge_cents"] == 20_000

    assert len(list_extension_requests(db, as_of=date(2026, 1, 12), hire_id=hire_id)) == 1
    customer_id = int(get_hire(db, hire_id)["customer_id"])
    assert len(list_extension_requests(db, as_of=date(2026, 1, 12), customer_id=customer_id)) == 1
    assert list_extension_requests(db, as_of=date(2026, 1, 12), status="applied") == []
    with pytest.raises(ValidationError):
        list_extension_requests(db, as_of=date(2026, 1, 12), status="maybe")
    with pytest.raises(ValidationError):
        list_extension_requests(db, as_of=date(2026, 1, 12), state="maybe")
    assert request["customer_name"] == "Acme"
