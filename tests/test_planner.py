from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ValidationError
from standfast.jobs import schedule_job
from standfast.leave import decide_leave, request_leave
from standfast.planner import find_slot, suggest_crews
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, create_vehicle

MONDAY = date(2026, 12, 21)


def _crew(db: Database, name: str, members: int = 2) -> tuple[int, list[int]]:
    crew = create_crew(db, actor="sam", name=name)
    crew_id = int(crew["id"])
    ids = []
    for index in range(members):
        crew = add_crew_member(db, actor="sam", crew_id=crew_id, name=f"{name}-{index}")
        ids.append(int(crew["members"][-1]["id"]))
    return crew_id, ids


def test_find_slot_skips_booked_and_leave_days(db: Database) -> None:
    crew_id, member_ids = _crew(db, "Alpha")
    customer = create_customer(db, actor="sam", name="Acme")
    # Monday booked 07:00-12:00; earliest 2h slot that day is 12:00.
    schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=MONDAY,
        start_time="07:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    slot = find_slot(
        db,
        kind="deliver",
        duration_minutes=120,
        window_from=MONDAY,
        window_to=MONDAY + timedelta(days=2),
        crew_id=crew_id,
    )
    assert slot["found"] is True
    assert (slot["date"], slot["start_time"], slot["end_time"]) == (
        "2026-12-21",
        "12:00",
        "14:00",
    )
    # Tuesday: member on approved leave, so a full-day search skips it.
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_ids[0],
        kind="holiday",
        starts_on=date(2026, 12, 22),
        ends_on=date(2026, 12, 22),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    slot = find_slot(
        db,
        kind="deliver",
        duration_minutes=600,
        window_from=date(2026, 12, 22),
        window_to=date(2026, 12, 23),
        crew_id=crew_id,
    )
    assert slot["found"] is True
    assert slot["date"] == "2026-12-23"
    assert slot["blocked_days"][0]["date"] == "2026-12-22"
    assert "leave" in slot["blocked_days"][0]["blockers"][0]


def test_find_slot_no_slot_explains_blockers(db: Database) -> None:
    crew_id, member_ids = _crew(db, "Alpha")
    leave = request_leave(
        db,
        actor="sam",
        member_id=member_ids[0],
        kind="holiday",
        starts_on=MONDAY,
        ends_on=date(2026, 12, 23),
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    slot = find_slot(
        db,
        kind="erect",
        duration_minutes=60,
        window_from=MONDAY,
        window_to=date(2026, 12, 23),
        crew_id=crew_id,
    )
    assert slot["found"] is False
    assert len(slot["blocked_days"]) == 3
    assert all(day["blockers"] for day in slot["blocked_days"])


def test_find_slot_any_crew_and_vehicle(db: Database) -> None:
    alpha_id, alpha_members = _crew(db, "Alpha")
    _beta_id, _beta_members = _crew(db, "Beta")
    vehicle = create_vehicle(db, actor="sam", registration="AB12 CDE", payload_kg=1000)
    leave = request_leave(
        db,
        actor="sam",
        member_id=alpha_members[0],
        kind="holiday",
        starts_on=MONDAY,
        ends_on=MONDAY,
    )
    decide_leave(db, actor="pat", leave_id=int(leave["id"]), approve=True)
    slot = find_slot(
        db,
        kind="deliver",
        duration_minutes=60,
        window_from=MONDAY,
        window_to=MONDAY,
        crew_size=2,
        vehicle_id=int(vehicle["id"]),
    )
    assert slot["found"] is True
    assert [crew["crew_name"] for crew in slot["suggested_crews"]] == ["Beta"]
    assert alpha_id != slot["suggested_crews"][0]["crew_id"]


def test_suggest_crews_ranking_and_reasons(db: Database) -> None:
    alpha_id, _ = _crew(db, "Alpha", members=2)
    _beta_id, _ = _crew(db, "Beta", members=1)
    _gamma_id, _ = _crew(db, "Gamma", members=3)
    customer = create_customer(db, actor="sam", name="Acme")
    # Alpha already booked 4h this week (another day), Gamma free.
    schedule_job(
        db,
        actor="sam",
        kind="deliver",
        scheduled_date=date(2026, 12, 22),
        start_time="08:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        crew_id=alpha_id,
    )
    result = suggest_crews(
        db,
        kind="deliver",
        on_date=MONDAY,
        start_time="08:00",
        end_time="10:00",
        min_members=2,
    )
    assert [crew["crew_name"] for crew in result["suggested"]] == ["Gamma", "Alpha"]
    assert result["suggested"][1]["week_booked_minutes"] == 240
    rejected = {crew["crew_name"]: crew["reasons"] for crew in result["rejected"]}
    assert "only 1 active member" in rejected["Beta"][0]


def test_planner_validation(db: Database) -> None:
    with pytest.raises(ValidationError):
        find_slot(db, kind="deliver", duration_minutes=721, window_from=MONDAY, window_to=MONDAY)
    with pytest.raises(ValidationError):
        find_slot(
            db,
            kind="deliver",
            duration_minutes=60,
            window_from=MONDAY,
            window_to=MONDAY - timedelta(days=1),
        )
    with pytest.raises(ValidationError):
        find_slot(
            db,
            kind="deliver",
            duration_minutes=60,
            window_from=MONDAY,
            window_to=MONDAY + timedelta(days=90),
        )
    with pytest.raises(ValidationError):
        find_slot(
            db,
            kind="deliver",
            duration_minutes=600,
            window_from=MONDAY,
            window_to=MONDAY,
            day_start="09:00",
            day_end="12:00",
        )
