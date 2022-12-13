from __future__ import annotations

from datetime import date

import pytest

from standfast.board import day_board, week_board
from standfast.catalogue import create_customer
from standfast.errors import ValidationError
from standfast.jobs import cancel_job, schedule_job
from standfast.leave import add_exception, decide_leave, request_leave
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew

MONDAY = date(2026, 12, 21)


def test_day_and_week_board(db: Database) -> None:
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(db, actor="sam", crew_id=int(crew["id"]), name="Jo")
    crew_id, member_id = int(crew["id"]), int(crew["members"][0]["id"])
    customer = create_customer(db, actor="sam", name="Acme")
    job = schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    cancelled = schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="11:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    cancel_job(db, actor="sam", job_id=int(cancelled["id"]), reason="customer moved it")
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_id,
        kind="holiday",
        starts_on=date(2026, 12, 23),
        ends_on=date(2026, 12, 23),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    add_exception(
        db,
        actor="sam",
        member_id=member_id,
        exception_date=MONDAY,
        reason="dentist",
        start_time="13:00",
        end_time="14:00",
    )
    board = day_board(db, on_date=MONDAY)
    assert board["weekday"] == "Monday"
    assert [row["reference"] for row in board["jobs"]] == [job["reference"]]
    assert board["counts"]["jobs"] == 1
    assert board["counts"]["crew_away"] == 1
    assert "dentist" in board["crew_away"][0]["reason"]
    wednesday = day_board(db, on_date=date(2026, 12, 23))
    assert wednesday["counts"]["crew_away"] == 1
    assert "holiday leave" in wednesday["crew_away"][0]["reason"]
    week = week_board(db, week_start=MONDAY)
    assert week["week_end"] == "2026-12-27"
    assert len(week["days"]) == 7
    assert week["counts"]["jobs"] == 1
    assert week["counts"]["crew_away"] == 2
    with pytest.raises(ValidationError):
        week_board(db, week_start=date(2026, 12, 22))


def test_board_counts_transfers_in_transit(db: Database) -> None:
    from standfast.board import day_board
    from standfast.catalogue import create_component
    from standfast.transfers import create_transfer, dispatch_transfer
    from standfast.yard_stock import put_away
    from standfast.yards import create_location, create_yard

    north = create_yard(db, actor="sam", name="North")
    south = create_yard(db, actor="sam", name="South")
    bay = create_location(db, actor="sam", yard_id=int(north["id"]), code="A1")
    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=100,
    )
    put_away(db, actor="sam", sku="TUBE-1", location_id=int(bay["id"]), quantity=10)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=int(north["id"]),
        to_yard_id=int(south["id"]),
        lines=[("TUBE-1", int(bay["id"]), 4, "serviceable")],
    )
    dispatch_transfer(db, actor="sam", order_id=int(order["id"]))
    board = day_board(db, on_date=date(2026, 12, 24))
    assert board["counts"]["transfers_in_transit"] == 1
    assert board["transfers_in_transit"][0]["in_transit_units"] == 4
