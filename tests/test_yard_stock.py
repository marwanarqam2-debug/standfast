"""Yard stock movements: put-away, pick, move and reconciliation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard, set_location_status


def seed(db: Database, actor: str, *, stock: int = 100, capacity: int = 0) -> tuple[int, int]:
    """A yard with one bay and 100 boards; returns (yard_id, location_id)."""
    yard = create_yard(db, actor=actor, name="North Yard")
    bay = create_location(
        db, actor=actor, yard_id=int(yard["id"]), code="A1", capacity_units=capacity
    )
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=stock,
        weight_grams=12000,
    )
    return int(yard["id"]), int(bay["id"])


def test_put_away_locates_units_and_reports_unlocated(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    row = put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=40)
    assert row["quantity"] == 40
    assert row["located_total"] == 40
    assert row["expected_in_yards"] == 100
    assert row["unlocated"] == 60
    assert row["location_code"] == "A1"
    row = put_away(db, actor=actor, sku="board-225", location_id=bay, quantity=60)
    assert row["quantity"] == 100
    assert row["unlocated"] == 0


def test_put_away_cannot_locate_more_than_expected(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_exceeds_stock"
    assert "only 100 are expected in yards (0 unlocated)" in excinfo.value.message


def test_put_away_respects_capacity_exactly(db: Database, actor: str) -> None:
    _, bay = seed(db, actor, capacity=50)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=50)
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_capacity_exceeded"
    assert "exceed capacity by 1" in excinfo.value.message


def test_put_away_validation_and_unknowns(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    with pytest.raises(ValidationError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=0)
    with pytest.raises(ValidationError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1, pool="lost")
    with pytest.raises(NotFoundError):
        put_away(db, actor=actor, sku="NOPE-1", location_id=bay, quantity=1)
    with pytest.raises(NotFoundError):
        put_away(db, actor=actor, sku="BOARD-225", location_id=999, quantity=1)
    set_location_status(db, actor=actor, location_id=bay, status="blocked")
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_not_active"


def test_expected_in_yards_excludes_on_hire_but_not_reserved(db: Database, actor: str) -> None:
    _, bay = seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=30)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    # Reserved boards are still physically in the yard: all 100 locate.
    row = put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    assert row["expected_in_yards"] == 100
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    # Now 30 are out; locating even one more would exceed the 70 expected.
    with pytest.raises(ConflictError) as excinfo:
        put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert "only 70 are expected in yards (-30 unlocated)" in excinfo.value.message


def test_damaged_pool_put_away_bounded_by_damaged_stock(db: Database, actor: str) -> None:
    yard_id, _ = seed(db, actor)
    quarantine = create_location(db, actor=actor, yard_id=yard_id, code="Q1", kind="quarantine")
    with pytest.raises(ConflictError):
        put_away(
            db,
            actor=actor,
            sku="BOARD-225",
            location_id=int(quarantine["id"]),
            quantity=1,
            pool="damaged",
        )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 5 WHERE sku = 'BOARD-225'")
    row = put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=5,
        pool="damaged",
    )
    assert row["expected_in_yards"] == 5
    assert row["unlocated"] == 0


def test_pick_takes_units_off_the_shelf(db: Database, actor: str) -> None:
    from standfast.yard_stock import pick

    _, bay = seed(db, actor)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    row = pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=30)
    assert row["quantity"] == 70
    assert row["located_total"] == 70
    assert row["unlocated"] == 30
    row = pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=70)
    assert row["quantity"] == 0  # emptied locations drop their row
    assert row["located_total"] == 0
    with pytest.raises(ConflictError) as excinfo:
        pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=1)
    assert excinfo.value.code == "location_insufficient_stock"
    assert "holds 0 serviceable unit(s)" in excinfo.value.message


def test_pick_validation_and_blocked_evacuation(db: Database, actor: str) -> None:
    from standfast.yard_stock import pick

    _, bay = seed(db, actor)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=10)
    with pytest.raises(ValidationError):
        pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=0)
    with pytest.raises(NotFoundError):
        pick(db, actor=actor, sku="BOARD-225", location_id=999, quantity=1)
    with pytest.raises(NotFoundError):
        pick(db, actor=actor, sku="NOPE-1", location_id=bay, quantity=1)
    # A blocked bay cannot be filled, but it can be emptied.
    with db.transaction() as conn:
        conn.execute("UPDATE yard_locations SET status = 'blocked' WHERE id = ?", (bay,))
    row = pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=10)
    assert row["quantity"] == 0


def test_move_conserves_located_total(db: Database, actor: str) -> None:
    from standfast.yard_stock import move

    yard_id, bay = seed(db, actor)
    rack = create_location(db, actor=actor, yard_id=yard_id, code="RACK-3", kind="rack")
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    row = move(
        db,
        actor=actor,
        sku="BOARD-225",
        from_location_id=bay,
        to_location_id=int(rack["id"]),
        quantity=25,
    )
    assert row["quantity"] == 25
    assert row["located_total"] == 100  # conserved
    assert row["unlocated"] == 0
    assert row["location_code"] == "RACK-3"


def test_move_refusals(db: Database, actor: str) -> None:
    from standfast.yard_stock import move

    yard_id, bay = seed(db, actor)
    small = create_location(db, actor=actor, yard_id=yard_id, code="B2", capacity_units=10)
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    with pytest.raises(ValidationError) as excinfo:
        move(db, actor=actor, sku="BOARD-225", from_location_id=bay, to_location_id=bay, quantity=1)
    assert excinfo.value.code == "location_move_same"
    with pytest.raises(ConflictError) as excinfo:
        move(
            db,
            actor=actor,
            sku="BOARD-225",
            from_location_id=bay,
            to_location_id=int(small["id"]),
            quantity=11,
        )
    assert excinfo.value.code == "location_capacity_exceeded"
    with pytest.raises(ConflictError) as excinfo:
        move(
            db,
            actor=actor,
            sku="BOARD-225",
            from_location_id=int(small["id"]),
            to_location_id=bay,
            quantity=1,
        )
    assert excinfo.value.code == "location_insufficient_stock"
    with pytest.raises(NotFoundError):
        move(db, actor=actor, sku="BOARD-225", from_location_id=bay, to_location_id=999, quantity=1)


def test_reconciliation_report_statuses(db: Database, actor: str) -> None:
    from standfast.analytics.yard import reconciliation_report
    from standfast.yard_stock import pick

    _, bay = seed(db, actor)
    rows = reconciliation_report(db)
    by_pool = {row["condition_pool"]: row for row in rows}
    assert by_pool["serviceable"]["expected_in_yards"] == 100
    assert by_pool["serviceable"]["located"] == 0
    assert by_pool["serviceable"]["unlocated"] == 100
    assert by_pool["serviceable"]["status"] == "unlocated"
    assert by_pool["damaged"]["status"] == "reconciled"

    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    assert reconciliation_report(db, discrepancies_only=True) == []
    pick(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=30)
    rows = reconciliation_report(db, sku="BOARD-225", discrepancies_only=True)
    assert len(rows) == 1
    assert rows[0]["unlocated"] == 30
    with pytest.raises(NotFoundError):
        reconciliation_report(db, sku="NOPE-1")


def test_reconciliation_flags_over_located_after_dispatch(db: Database, actor: str) -> None:
    from standfast.analytics.yard import reconciliation_report

    _, bay = seed(db, actor)
    customer = create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=30)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=100)
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))  # dispatched without picking
    rows = reconciliation_report(db, discrepancies_only=True)
    assert len(rows) == 1
    assert rows[0]["status"] == "over_located"
    assert rows[0]["expected_in_yards"] == 70
    assert rows[0]["located"] == 100
    assert rows[0]["unlocated"] == -30


def test_stock_by_location_and_component_location_listing(db: Database, actor: str) -> None:
    from standfast.analytics.yard import list_component_locations, stock_by_location

    yard_id, bay = seed(db, actor, capacity=200)
    empty = create_location(db, actor=actor, yard_id=yard_id, code="B2")
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=40)
    report = stock_by_location(db)
    assert [row["code"] for row in report] == ["A1", "B2"]
    assert report[0]["units_stored"] == 40
    assert report[0]["capacity_remaining"] == 160
    assert report[0]["stock"] == [
        {
            "sku": "BOARD-225",
            "component_name": "Scaffold board",
            "condition_pool": "serviceable",
            "quantity": 40,
        }
    ]
    assert report[1]["stock"] == []  # empty bays still show
    assert stock_by_location(db, yard_id=yard_id)[0]["code"] == "A1"
    with pytest.raises(NotFoundError):
        stock_by_location(db, yard_id=999)

    rows = list_component_locations(db, sku="BOARD-225")
    assert len(rows) == 1
    assert rows[0]["location_code"] == "A1"
    assert list_component_locations(db, location_id=int(empty["id"])) == []
    with pytest.raises(NotFoundError):
        list_component_locations(db, sku="NOPE-1")
    with pytest.raises(NotFoundError):
        list_component_locations(db, location_id=999)


def _hire_with_boards(db: Database, actor: str, quantity: int, *, reserve: bool = True) -> int:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=quantity)
    if reserve:
        reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def test_pick_list_allocates_deterministically(db: Database, actor: str) -> None:
    from standfast.analytics.yard import pick_list

    yard_id, bay = seed(db, actor)
    rack = create_location(db, actor=actor, yard_id=yard_id, code="A0", kind="rack")
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=40)
    put_away(db, actor=actor, sku="BOARD-225", location_id=int(rack["id"]), quantity=40)
    hire_id = _hire_with_boards(db, actor, 50)
    result = pick_list(db, hire_id=hire_id)
    assert result["reference"] == "SF-000001"
    assert result["total_shortfall"] == 0
    line = result["lines"][0]
    assert line["quantity_required"] == 50
    assert line["located_available"] == 80
    # Yard name, then location code: A0 before A1 regardless of put-away order.
    assert [(a["location_code"], a["quantity"]) for a in line["allocations"]] == [
        ("A0", 40),
        ("A1", 10),
    ]


def test_pick_list_reports_shortfall_and_ignores_damaged(db: Database, actor: str) -> None:
    from standfast.analytics.yard import pick_list

    yard_id, bay = seed(db, actor)
    quarantine = create_location(db, actor=actor, yard_id=yard_id, code="Q1", kind="quarantine")
    put_away(db, actor=actor, sku="BOARD-225", location_id=bay, quantity=20)
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 10 WHERE sku = 'BOARD-225'")
    put_away(
        db,
        actor=actor,
        sku="BOARD-225",
        location_id=int(quarantine["id"]),
        quantity=10,
        pool="damaged",
    )
    hire_id = _hire_with_boards(db, actor, 50)
    result = pick_list(db, hire_id=hire_id)
    line = result["lines"][0]
    assert line["located_available"] == 20  # damaged pool never allocated
    assert line["allocated"] == 20
    assert line["shortfall"] == 30
    assert result["total_shortfall"] == 30


def test_pick_list_hire_states(db: Database, actor: str) -> None:
    from standfast.analytics.yard import pick_list
    from standfast.errors import StateError

    seed(db, actor)
    draft_id = _hire_with_boards(db, actor, 10, reserve=False)
    assert pick_list(db, hire_id=draft_id)["hire_status"] == "draft"
    with pytest.raises(NotFoundError):
        pick_list(db, hire_id=999)
    reserve_hire(db, actor=actor, hire_id=draft_id)
    dispatch_hire(db, actor=actor, hire_id=draft_id)
    with pytest.raises(StateError) as excinfo:
        pick_list(db, hire_id=draft_id)
    assert excinfo.value.code == "pick_list_hire_state_invalid"
    assert excinfo.value.exit_code == 1
