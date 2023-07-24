"""Budgets: lifecycle, lines, spread arithmetic, allocations."""

from __future__ import annotations

import pytest

from standfast.budgets import (
    activate_budget,
    budget_months,
    category_kind,
    close_budget,
    create_budget,
    get_budget,
    list_budgets,
    month_add,
    parse_month,
    set_allocation,
    set_budget_line,
    spread_annual_line,
)
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database
from standfast.yards import create_yard


def test_month_arithmetic() -> None:
    assert month_add("2026-12", 1) == "2027-01"
    assert month_add("2026-01", -1) == "2025-12"
    assert month_add("2026-04", 12) == "2027-04"
    assert budget_months("2026-11", 3) == ["2026-11", "2026-12", "2027-01"]
    assert parse_month("2026-04") == "2026-04"
    for bad in ("2026-13", "2026-4", "April", ""):
        with pytest.raises(ValidationError):
            parse_month(bad)


def test_category_kinds() -> None:
    assert category_kind("hire_revenue") == "revenue"
    assert category_kind("labour") == "cost"
    with pytest.raises(ValidationError):
        category_kind("marketing")


def _budget(db: Database, actor: str) -> int:
    row = create_budget(db, actor=actor, name="FY27", start_month="2026-04", months=12)
    assert row["reference"].startswith("BUD-")
    assert row["status"] == "draft"
    return int(row["id"])


def test_create_validation_and_duplicate(db: Database, actor: str) -> None:
    _budget(db, actor)
    with pytest.raises(ConflictError):
        create_budget(db, actor=actor, name="FY27", start_month="2027-04")
    with pytest.raises(ValidationError):
        create_budget(db, actor=actor, name="X", start_month="2026-13")
    with pytest.raises(ValidationError):
        create_budget(db, actor=actor, name="X", start_month="2026-04", months=37)
    with pytest.raises(NotFoundError):
        get_budget(db, 999)


def test_lines_upsert_and_bounds(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    line = set_budget_line(
        db, actor=actor, budget_id=budget_id, category="labour", month="2026-04", amount_cents=1000
    )
    assert line["kind"] == "cost"
    set_budget_line(
        db, actor=actor, budget_id=budget_id, category="labour", month="2026-04", amount_cents=1500
    )
    shown = get_budget(db, budget_id)
    assert len(shown["lines"]) == 1
    assert shown["total_cost_cents"] == 1500
    assert shown["months_list"][0] == "2026-04" and shown["months_list"][-1] == "2027-03"
    with pytest.raises(ValidationError):
        set_budget_line(
            db, actor=actor, budget_id=budget_id, category="labour", month="2027-04", amount_cents=1
        )
    with pytest.raises(ValidationError):
        set_budget_line(
            db,
            actor=actor,
            budget_id=budget_id,
            category="labour",
            month="2026-05",
            amount_cents=-1,
        )


def test_spread_exact_cents(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    rows = spread_annual_line(
        db, actor=actor, budget_id=budget_id, category="hire_revenue", total_cents=100_001
    )
    amounts = [int(row["amount_cents"]) for row in rows]
    assert sum(amounts) == 100_001
    assert amounts[:5] == [8334] * 5  # 100001 = 12*8333 + 5
    assert amounts[5:] == [8333] * 7
    assert get_budget(db, budget_id)["total_revenue_cents"] == 100_001


def test_allocations_cap_and_removal(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    north = create_yard(db, actor=actor, name="North")
    south = create_yard(db, actor=actor, name="South")
    set_allocation(
        db, actor=actor, budget_id=budget_id, yard_id=int(north["id"]), allocation_bp=6000
    )
    with pytest.raises(ConflictError):
        set_allocation(
            db, actor=actor, budget_id=budget_id, yard_id=int(south["id"]), allocation_bp=4001
        )
    set_allocation(
        db, actor=actor, budget_id=budget_id, yard_id=int(south["id"]), allocation_bp=4000
    )
    assert len(get_budget(db, budget_id)["allocations"]) == 2
    set_allocation(db, actor=actor, budget_id=budget_id, yard_id=int(south["id"]), allocation_bp=0)
    assert len(get_budget(db, budget_id)["allocations"]) == 1
    with pytest.raises(NotFoundError):
        set_allocation(db, actor=actor, budget_id=budget_id, yard_id=999, allocation_bp=1)
    with pytest.raises(ValidationError):
        set_allocation(
            db, actor=actor, budget_id=budget_id, yard_id=int(north["id"]), allocation_bp=10001
        )


def test_lifecycle_freezes_lines(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    with pytest.raises(StateError):
        activate_budget(db, actor=actor, budget_id=budget_id)  # no lines yet
    with pytest.raises(StateError):
        close_budget(db, actor=actor, budget_id=budget_id)  # draft cannot close
    set_budget_line(
        db, actor=actor, budget_id=budget_id, category="fuel", month="2026-04", amount_cents=500
    )
    assert activate_budget(db, actor=actor, budget_id=budget_id)["status"] == "active"
    with pytest.raises(StateError):
        set_budget_line(
            db, actor=actor, budget_id=budget_id, category="fuel", month="2026-05", amount_cents=1
        )
    yard = create_yard(db, actor=actor, name="North")
    with pytest.raises(StateError):
        set_allocation(
            db, actor=actor, budget_id=budget_id, yard_id=int(yard["id"]), allocation_bp=1
        )
    assert close_budget(db, actor=actor, budget_id=budget_id)["status"] == "closed"
    # Name frees up once closed.
    create_budget(db, actor=actor, name="FY27", start_month="2027-04")
    assert [row["status"] for row in list_budgets(db)] == ["closed", "draft"]
    assert len(list_budgets(db, status="draft")) == 1
    with pytest.raises(ValidationError):
        list_budgets(db, status="archived")
