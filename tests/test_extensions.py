from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.extensions import (
    apply_extension_request,
    approve_extension_request,
    create_extension_request,
    get_extension_request,
    list_extension_requests,
    reject_extension_request,
    withdraw_extension_request,
)
from standfast.hire_variations import extend_hire
from standfast.hires import add_line, cancel_hire, create_hire, get_hire, reserve_hire
from standfast.store import Database

START = date(2026, 1, 5)
END = date(2026, 1, 19)


def seed(
    db: Database,
    actor: str,
    *,
    credit_limit_cents: int = 0,
    stock_total: int = 50,
    expected_end: date = END,
) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=credit_limit_cents)
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=stock_total,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=START,
        expected_end_date=expected_end,
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    return int(hire["id"])


def ask(db: Database, hire_id: int, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": "sam",
        "hire_id": hire_id,
        "requested_by": "Jo at Acme",
        "requested_on": date(2026, 1, 12),
        "requested_end": date(2026, 2, 2),
        "reason": "brickwork overran",
    }
    values.update(overrides)
    return create_extension_request(db, **values)  # type: ignore[arg-type]


def test_request_snapshots_pricing_and_applies_once(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    request = ask(db, hire_id)
    assert request["reference"] == "EXT-000001"
    assert request["status"] == "pending"
    assert request["derived_status"] == "pending"
    assert request["current_expected_end"] == "2026-01-19"
    assert request["extra_weeks"] == 2
    assert request["weekly_total_cents"] == 10_000
    assert request["extension_charge_cents"] == 20_000
    assert request["reresolved_weekly_total_cents"] == 10_000
    assert request["rate_variance_bp"] == 0
    assert request["credit_ok"] == 1
    assert request["stock_ok"] == 1
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-01-19"

    with pytest.raises(ConflictError) as pending:
        ask(db, hire_id)
    assert pending.value.code == "extension_request_pending_exists"

    with pytest.raises(ConflictError) as segregated:
        approve_extension_request(
            db, actor="sam", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
        )
    assert segregated.value.code == "extension_decision_segregated"

    approved = approve_extension_request(
        db,
        actor="lee",
        request_id=int(request["id"]),
        decided_on=date(2026, 1, 13),
        decision_reason="site checked",
    )
    assert approved["status"] == "approved"
    assert approved["decided_by"] == "lee"

    applied = apply_extension_request(
        db, actor="lee", request_id=int(request["id"]), applied_on=date(2026, 1, 14)
    )
    assert applied["status"] == "applied"
    assert applied["applied_by"] == "lee"
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-02-02"

    with pytest.raises(StateError) as again:
        apply_extension_request(
            db, actor="lee", request_id=int(request["id"]), applied_on=date(2026, 1, 15)
        )
    assert again.value.code == "extension_request_transition_invalid"
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-02-02"


def test_request_validation_and_locked_hire(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    with pytest.raises(ValidationError) as not_later:
        ask(db, hire_id, requested_end=END)
    assert not_later.value.code == "hire_extension_not_later"
    with pytest.raises(ValidationError) as expiry:
        ask(db, hire_id, expires_on=date(2026, 1, 11))
    assert expiry.value.code == "extension_expiry_before_request"
    with pytest.raises(NotFoundError):
        ask(db, 999)
    with pytest.raises(ValidationError):
        ask(db, hire_id, requested_by="  ")
    with pytest.raises(ValidationError):
        ask(db, hire_id, reason="")
    cancel_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError) as locked:
        ask(db, hire_id)
    assert locked.value.code == "hire_extend_locked"


def test_reject_and_withdraw_paths(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id)
    with pytest.raises(ValidationError) as reason:
        reject_extension_request(
            db,
            actor="lee",
            request_id=int(request["id"]),
            decided_on=date(2026, 1, 13),
            decision_reason=" ",
        )
    assert reason.value.code == "extension_rejection_reason_required"
    rejected = reject_extension_request(
        db,
        actor="lee",
        request_id=int(request["id"]),
        decided_on=date(2026, 1, 13),
        decision_reason="crew unavailable",
    )
    assert rejected["status"] == "rejected"
    assert rejected["decision_reason"] == "crew unavailable"

    second = ask(db, hire_id, requested_on=date(2026, 1, 14))
    with pytest.raises(ConflictError) as not_recorder:
        withdraw_extension_request(
            db,
            actor="lee",
            request_id=int(second["id"]),
            withdrawn_on=date(2026, 1, 15),
            reason="customer changed mind",
        )
    assert not_recorder.value.code == "extension_withdraw_not_recorder"
    withdrawn = withdraw_extension_request(
        db,
        actor="sam",
        request_id=int(second["id"]),
        withdrawn_on=date(2026, 1, 15),
        reason="customer changed mind",
    )
    assert withdrawn["status"] == "withdrawn"
    assert withdrawn["decided_by"] == "sam"


def test_expired_pending_request_cannot_be_decided(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id, expires_on=date(2026, 1, 14))
    current = get_extension_request(db, int(request["id"]), as_of=date(2026, 1, 14))
    assert current["derived_status"] == "pending"
    expired = get_extension_request(db, int(request["id"]), as_of=date(2026, 1, 15))
    assert expired["derived_status"] == "expired"
    assert expired["days_pending"] == 3
    assert [
        row["id"] for row in list_extension_requests(db, as_of=date(2026, 1, 15), state="expired")
    ] == [request["id"]]
    with pytest.raises(StateError) as raised:
        approve_extension_request(
            db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 15)
        )
    assert raised.value.code == "extension_request_expired"


def test_stale_approved_request_refuses_to_apply(db: Database, actor: str) -> None:
    hire_id = seed(db, actor)
    request = ask(db, hire_id)
    approve_extension_request(
        db, actor="lee", request_id=int(request["id"]), decided_on=date(2026, 1, 13)
    )
    extend_hire(
        db,
        actor=actor,
        hire_id=hire_id,
        new_expected_end=date(2026, 1, 26),
        reason="direct variation",
    )
    with pytest.raises(ConflictError) as stale:
        apply_extension_request(
            db, actor="lee", request_id=int(request["id"]), applied_on=date(2026, 1, 14)
        )
    assert stale.value.code == "extension_request_stale"
    assert get_hire(db, hire_id)["expected_end_date"] == "2026-01-26"
    assert get_extension_request(db, int(request["id"]), as_of=date(2026, 1, 14))["status"] == (
        "approved"
    )


def test_within_same_chargeable_week_costs_nothing(db: Database, actor: str) -> None:
    hire_id = seed(db, actor, expected_end=date(2026, 1, 18))
    request = ask(db, hire_id, requested_end=date(2026, 1, 19))
    # 13 and 14 days both bill two whole weeks, so no extra charge.
    assert request["extra_weeks"] == 0
    assert request["extension_charge_cents"] == 0
