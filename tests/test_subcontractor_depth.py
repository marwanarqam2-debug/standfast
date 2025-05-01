"""Subcontractor depth: rates, capacity calendar, defects."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hires import create_hire
from standfast.store import Database
from standfast.subcontractor_capacity import capacity_calendar, set_capacity
from standfast.subcontractor_depth import (
    add_rate,
    list_defects,
    list_rates,
    raise_defect,
    rate_lookup,
    resolve_defect,
    retire_rate,
)
from standfast.subcontractor_work import issue_work_order
from standfast.subcontractors import create_subcontractor

DAY = date(2026, 12, 28)


def seed(db: Database, actor: str) -> tuple[int, int]:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 1, 31),
    )
    sub = create_subcontractor(
        db,
        actor=actor,
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2027, 12, 31),
    )
    return int(sub["id"]), int(hire["id"])


def test_framework_rates_windows_and_lookup(db: Database, actor: str) -> None:
    sub_id, _hire_id = seed(db, actor)
    rate = add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="two-person crew",
        rate_cents=45_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    assert rate["rate_cents"] == 45_000
    with pytest.raises(ConflictError) as raised:
        add_rate(
            db,
            actor=actor,
            subcontractor_id=sub_id,
            rate_kind="day",
            description="two-person crew",
            rate_cents=47_000,
            valid_from=date(2026, 6, 1),
        )
    assert raised.value.code == "sub_rate_overlap"
    # a different description may overlap; the next window may follow
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="supervisor",
        rate_cents=30_000,
        valid_from=date(2026, 1, 1),
    )
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="two-person crew",
        rate_cents=47_000,
        valid_from=date(2027, 1, 1),
    )
    found = rate_lookup(
        db, subcontractor_id=sub_id, rate_kind="day", on_date=DAY, description="two-person crew"
    )
    assert found["found"] is True
    assert found["rates"][0]["rate_cents"] == 45_000
    missing = rate_lookup(db, subcontractor_id=sub_id, rate_kind="hour", on_date=DAY)
    assert missing["found"] is False and missing["exit_code"] == 1
    retire_rate(db, actor=actor, rate_id=int(rate["id"]))
    assert len(list_rates(db, subcontractor_id=sub_id, status="active")) == 2
    with pytest.raises(StateError):
        retire_rate(db, actor=actor, rate_id=int(rate["id"]))
    with pytest.raises(ValidationError):
        add_rate(
            db,
            actor=actor,
            subcontractor_id=sub_id,
            rate_kind="day",
            description="x",
            rate_cents=0,
            valid_from=DAY,
        )


def test_capacity_calendar_overcommitment(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    set_capacity(db, actor=actor, subcontractor_id=sub_id, capacity_date=DAY, crews_available=1)
    restated = set_capacity(
        db, actor=actor, subcontractor_id=sub_id, capacity_date=DAY, crews_available=1
    )
    assert restated["crews_available"] == 1
    for index in range(2):
        issue_work_order(
            db,
            actor=actor,
            subcontractor_id=sub_id,
            description=f"elevation {index}",
            agreed_price_cents=100_000,
            scheduled_date=DAY,
            hire_id=hire_id,
        )
    calendar = capacity_calendar(db, date_from=DAY, date_to=DAY)
    entry = calendar["calendar"][0]
    assert entry["work_orders"] == 2
    assert entry["overcommitted"] is True
    assert entry["headroom_crews"] == -1
    assert calendar["exit_code"] == 1
    # work with no stated capacity is named, not assumed covered
    issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="later",
        agreed_price_cents=100_000,
        scheduled_date=date(2026, 12, 29),
        hire_id=hire_id,
    )
    calendar = capacity_calendar(db, date_from=DAY, date_to=date(2026, 12, 29))
    assert calendar["unstated_with_work"] == 1
    unstated = next(row for row in calendar["calendar"] if not row["capacity_stated"])
    assert unstated["crews_available"] is None
    assert unstated["headroom_crews"] is None


def test_defects_raise_and_resolve(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=100_000,
        scheduled_date=DAY,
        hire_id=hire_id,
    )
    defect = raise_defect(
        db,
        actor=actor,
        work_order_id=int(order["id"]),
        severity="major",
        description="missing ties on level 3",
        raised_on=DAY,
    )
    assert defect["subcontractor_id"] == sub_id
    assert len(list_defects(db, subcontractor_id=sub_id, status="open")) == 1
    with pytest.raises(ValidationError):
        resolve_defect(
            db,
            actor=actor,
            defect_id=int(defect["id"]),
            resolved_on=date(2026, 12, 27),
            resolution="ties fitted",
        )
    resolved = resolve_defect(
        db,
        actor="pat",
        defect_id=int(defect["id"]),
        resolved_on=date(2026, 12, 30),
        resolution="ties fitted and inspected",
    )
    assert resolved["status"] == "resolved"
    with pytest.raises(StateError):
        resolve_defect(
            db,
            actor="pat",
            defect_id=int(defect["id"]),
            resolved_on=date(2026, 12, 31),
            resolution="again",
        )


def test_issue_from_framework_rate(db: Database, actor: str) -> None:
    from standfast.subcontractor_depth import issue_from_rate

    sub_id, hire_id = seed(db, actor)
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="two-person crew",
        rate_cents=45_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    order = issue_from_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="two-person crew",
        quantity=3,
        scheduled_date=DAY,
        hire_id=hire_id,
    )
    assert order["agreed_price_cents"] == 135_000
    assert order["framework_rate_cents"] == 45_000
    assert "two-person crew" in order["description"]
    with pytest.raises(StateError):
        issue_from_rate(
            db,
            actor=actor,
            subcontractor_id=sub_id,
            rate_kind="day",
            description="two-person crew",
            quantity=1,
            scheduled_date=date(2027, 2, 1),
            hire_id=hire_id,
        )


def test_get_subcontractor_includes_depth(db: Database, actor: str) -> None:
    from standfast.subcontractor_capacity import set_capacity
    from standfast.subcontractors import get_subcontractor

    sub_id, _hire_id = seed(db, actor)
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="crew",
        rate_cents=45_000,
        valid_from=date(2026, 1, 1),
    )
    set_capacity(db, actor=actor, subcontractor_id=sub_id, capacity_date=DAY, crews_available=2)
    firm = get_subcontractor(db, sub_id)
    assert len(firm["framework_rates"]) == 1
    assert len(firm["capacity"]) == 1
    assert firm["defects"] == []


def test_rate_expiry_report(db: Database, actor: str) -> None:
    from standfast.subcontractor_depth import rate_expiry_report

    sub_id, _hire_id = seed(db, actor)
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="day",
        description="crew",
        rate_cents=45_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    add_rate(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        rate_kind="hour",
        description="labourer",
        rate_cents=3_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 6, 30),
    )
    report = rate_expiry_report(db, as_of=DAY, within_days=30)
    assert report["expired"] == 1
    assert report["expiring"] == 1
    assert report["exit_code"] == 1
    assert report["rates"][0]["state"] == "expired"
