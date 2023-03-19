"""Subcontractor work orders: gates, segregation, lifecycle."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import StateError, ValidationError
from standfast.hires import create_hire
from standfast.store import Database
from standfast.subcontractor_work import (
    cancel_work_order,
    complete_work_order,
    issue_work_order,
    list_work_orders,
    start_work_order,
)
from standfast.subcontractors import create_subcontractor


def seed(db: Database, actor: str) -> tuple[int, int]:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
    )
    sub = create_subcontractor(
        db,
        actor=actor,
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2026, 12, 31),
    )
    return int(sub["id"]), int(hire["id"])


def _order(db: Database, actor: str, sub_id: int, hire_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "subcontractor_id": sub_id,
        "description": "erect north elevation",
        "agreed_price_cents": 150_000,
        "scheduled_date": date(2026, 2, 3),
        "hire_id": hire_id,
    }
    kwargs.update(overrides)
    return issue_work_order(db, **kwargs)


def test_issue_start_complete_segregated(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    order = _order(db, actor, sub_id, hire_id)
    assert order["reference"] == "SWO-000001"
    started = start_work_order(
        db, actor=actor, work_order_id=order["id"], started_on=date(2026, 2, 3)
    )
    assert started["status"] == "in_progress"
    with pytest.raises(StateError):
        complete_work_order(
            db, actor=actor, work_order_id=order["id"], completed_on=date(2026, 2, 5)
        )
    completed = complete_work_order(
        db, actor="pat", work_order_id=order["id"], completed_on=date(2026, 2, 5)
    )
    assert completed["status"] == "completed"
    assert completed["signed_off_by"] == "pat"
    assert [row["id"] for row in list_work_orders(db, status="completed")] == [order["id"]]


def test_issue_gates(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    with pytest.raises(ValidationError):
        issue_work_order(
            db,
            actor=actor,
            subcontractor_id=sub_id,
            description="x",
            agreed_price_cents=1000,
            scheduled_date=date(2026, 2, 3),
        )
    with pytest.raises(StateError):
        # Insurance expires 2026-12-31; scheduling beyond is refused.
        _order(db, actor, sub_id, hire_id, scheduled_date=date(2027, 1, 5))


def test_cancel_open_only(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    order = _order(db, actor, sub_id, hire_id)
    cancelled = cancel_work_order(
        db, actor=actor, work_order_id=order["id"], reason="job postponed"
    )
    assert cancelled["status"] == "cancelled"
    with pytest.raises(StateError):
        start_work_order(db, actor=actor, work_order_id=order["id"], started_on=date(2026, 2, 3))
