"""Activation gates, payment allocation, completion transfer."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_hire_purchase import draft, seed

from standfast.components import get_component
from standfast.errors import ConflictError, StateError
from standfast.hire_purchase import create_agreement, get_agreement
from standfast.hire_purchase_lifecycle import (
    activate_agreement,
    cancel_agreement,
    record_payment,
)
from standfast.store import Database


def active(db: Database) -> dict[str, object]:
    agreement = draft(db, seed(db))
    agreement_id = int(agreement["id"])
    record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="deposit",
        paid_on=date(2026, 1, 15),
        amount_cents=10_000,
    )
    return activate_agreement(
        db, actor="sam", agreement_id=agreement_id, activated_on=date(2026, 1, 15)
    )


def test_activation_commits_stock(db: Database) -> None:
    agreement = active(db)
    assert agreement["status"] == "active"
    tube = get_component(db, "TUBE-48")
    assert tube["hp_committed"] == 50
    assert tube["owned_available"] == 50
    assert tube["available"] == 50


def test_activation_refused_until_deposit_paid(db: Database) -> None:
    agreement = draft(db, seed(db))
    with pytest.raises(ConflictError) as caught:
        activate_agreement(
            db, actor="sam", agreement_id=int(agreement["id"]), activated_on=date(2026, 1, 15)
        )
    assert caught.value.code == "hp_deposit_unpaid"


def test_activation_refused_beyond_stock(db: Database) -> None:
    customer_id = seed(db)
    agreement = create_agreement(
        db,
        actor="sam",
        customer_id=customer_id,
        start_on=date(2026, 1, 15),
        term_months=12,
        lines=[("TUBE-48", 101, None)],
    )
    with pytest.raises(ConflictError) as caught:
        activate_agreement(
            db, actor="sam", agreement_id=int(agreement["id"]), activated_on=date(2026, 1, 15)
        )
    assert caught.value.code == "hp_stock_unavailable"


def test_instalment_allocation_oldest_first_and_completion(db: Database) -> None:
    agreement = active(db)
    agreement_id = int(agreement["id"])
    schedule = agreement["schedule"]
    assert isinstance(schedule, list)
    first = int(schedule[0]["amount_cents"])
    agreement = record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="instalment",
        paid_on=date(2026, 2, 15),
        amount_cents=first + 100,
    )
    schedule = agreement["schedule"]
    assert isinstance(schedule, list)
    assert schedule[0]["paid_cents"] == first
    assert schedule[1]["paid_cents"] == 100
    remaining = int(agreement["remaining_cents"])
    agreement = record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="instalment",
        paid_on=date(2026, 3, 1),
        amount_cents=remaining,
    )
    assert agreement["status"] == "completed"
    assert agreement["remaining_cents"] == 0
    tube = get_component(db, "TUBE-48")
    assert tube["stock_total"] == 50  # 100 owned - 50 transferred
    assert tube["hp_committed"] == 0
    with pytest.raises(StateError):
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="instalment",
            paid_on=date(2026, 3, 2),
            amount_cents=1,
        )


def test_overpayment_refused(db: Database) -> None:
    agreement = active(db)
    with pytest.raises(ConflictError) as caught:
        record_payment(
            db,
            actor="sam",
            agreement_id=int(agreement["id"]),
            kind="instalment",
            paid_on=date(2026, 2, 1),
            amount_cents=int(agreement["remaining_cents"]) + 1,
        )
    assert caught.value.code == "hp_overpayment"


def test_full_deposit_completes_at_activation(db: Database) -> None:
    customer_id = seed(db)
    agreement = create_agreement(
        db,
        actor="sam",
        customer_id=customer_id,
        start_on=date(2026, 1, 15),
        term_months=12,
        lines=[("BOARD-225", 10, None)],
        deposit_cents=24_000,
    )
    agreement_id = int(agreement["id"])
    record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="deposit",
        paid_on=date(2026, 1, 15),
        amount_cents=24_000,
    )
    agreement = activate_agreement(
        db, actor="sam", agreement_id=agreement_id, activated_on=date(2026, 1, 15)
    )
    assert agreement["status"] == "completed"
    assert get_component(db, "BOARD-225")["stock_total"] == 40


def test_cancel_draft_only(db: Database) -> None:
    customer_id = seed(db)
    agreement = draft(db, customer_id)
    cancelled = cancel_agreement(
        db,
        actor="sam",
        agreement_id=int(agreement["id"]),
        cancelled_on=date(2026, 1, 20),
        reason="customer withdrew",
    )
    assert cancelled["status"] == "cancelled"
    live = draft(db, customer_id)
    record_payment(
        db,
        actor="sam",
        agreement_id=int(live["id"]),
        kind="deposit",
        paid_on=date(2026, 1, 15),
        amount_cents=10_000,
    )
    live = activate_agreement(
        db, actor="sam", agreement_id=int(live["id"]), activated_on=date(2026, 1, 15)
    )
    with pytest.raises(StateError):
        cancel_agreement(
            db,
            actor="sam",
            agreement_id=int(live["id"]),
            cancelled_on=date(2026, 2, 1),
            reason="too late",
        )
    assert get_agreement(db, int(live["id"]))["status"] == "active"
