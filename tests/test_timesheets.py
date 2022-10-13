from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, ValidationError
from standfast.store import Database
from standfast.timesheets import (
    add_entry,
    create_timesheet,
    entry_cost_cents,
    monday_of,
    remove_entry,
)
from standfast.workforce import add_crew_member, create_crew, set_member_rate

MONDAY = date(2026, 12, 21)


def _member(db: Database, rate: int = 2400) -> int:
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=rate
    )
    return int(crew["members"][0]["id"])


def test_monday_and_cost_arithmetic() -> None:
    assert monday_of(date(2026, 12, 24)) == MONDAY
    assert monday_of(MONDAY) == MONDAY
    # 60 min at 2400c/h = 2400; overtime 1.5x = 3600.
    assert entry_cost_cents(60, 2400, "standard", 15000) == 2400
    assert entry_cost_cents(60, 2400, "overtime", 15000) == 3600
    # Half-up: 1 min at 100c/h = 1.666.. -> 2; 3 min at 10c/h = 0.5 -> 1.
    assert entry_cost_cents(1, 100, "standard", 15000) == 2
    assert entry_cost_cents(3, 10, "standard", 15000) == 1
    assert entry_cost_cents(1, 10, "standard", 15000) == 0


def test_create_requires_monday_and_unique_week(db: Database) -> None:
    member_id = _member(db)
    with pytest.raises(ValidationError) as caught:
        create_timesheet(db, actor="sam", member_id=member_id, week_start=date(2026, 12, 22))
    assert caught.value.code == "timesheet_week_not_monday"
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    assert sheet["status"] == "draft"
    with pytest.raises(ConflictError):
        create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)


def test_overtime_split_at_threshold_boundary(db: Database) -> None:
    member_id = _member(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    # Exactly 480 worked minutes: all standard.
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=480)
    assert sheet["minutes_by_kind"] == {"standard": 480}
    assert sheet["total_cost_cents"] == 8 * 2400
    # One more minute: overtime at 1.5x -> 2400*1.5/60 = 60.
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=1)
    assert sheet["minutes_by_kind"] == {"standard": 480, "overtime": 1}
    assert sheet["total_cost_cents"] == 8 * 2400 + 60
    # Straddling entry on Tuesday: 400 standard + 200 -> 80 standard, 120 overtime.
    tuesday = date(2026, 12, 22)
    add_entry(db, actor="sam", timesheet_id=sid, entry_date=tuesday, minutes=400)
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=tuesday, minutes=200)
    assert sheet["minutes_by_kind"]["standard"] == 480 + 480
    assert sheet["minutes_by_kind"]["overtime"] == 1 + 120
    # Travel counts toward the threshold but keeps its kind under it.
    wednesday = date(2026, 12, 23)
    sheet = add_entry(
        db, actor="sam", timesheet_id=sid, entry_date=wednesday, minutes=60, kind="travel"
    )
    assert sheet["minutes_by_kind"]["travel"] == 60


def test_caps_and_leave_rules(db: Database) -> None:
    member_id = _member(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    with pytest.raises(ConflictError) as caught:
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=961)
    assert caught.value.code == "timesheet_daily_cap_exceeded"
    add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=480, kind="sick")
    with pytest.raises(ConflictError) as caught:
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=1, kind="holiday")
    assert caught.value.code == "timesheet_leave_cap_exceeded"
    # Sick does not consume the overtime threshold: 480 worked still standard.
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=480)
    assert sheet["minutes_by_kind"]["standard"] == 480
    with pytest.raises(ValidationError):
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=date(2026, 12, 28), minutes=60)


def test_weekly_cap(db: Database) -> None:
    member_id = _member(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    for offset in range(6):  # 6 x 600 = 3600 exactly
        add_entry(
            db,
            actor="sam",
            timesheet_id=sid,
            entry_date=date(2026, 12, 21 + offset),
            minutes=600,
        )
    with pytest.raises(ConflictError) as caught:
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=date(2026, 12, 27), minutes=1)
    assert caught.value.code == "timesheet_weekly_cap_exceeded"


def test_rate_required_and_snapshot(db: Database) -> None:
    member_id = _member(db, rate=0)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    with pytest.raises(ConflictError) as caught:
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=60)
    assert caught.value.code == "member_rate_not_recorded"
    set_member_rate(db, actor="sam", member_id=member_id, hourly_rate_cents=2000)
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=60)
    assert sheet["total_cost_cents"] == 2000
    # A later rise does not reprice the recorded entry.
    set_member_rate(db, actor="sam", member_id=member_id, hourly_rate_cents=3000)
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=date(2026, 12, 22), minutes=60)
    assert sheet["total_cost_cents"] == 2000 + 3000
    assert sheet["entries"][0]["rate_cents_snapshot"] == 2000


def test_remove_entry(db: Database) -> None:
    member_id = _member(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=60)
    entry_id = int(sheet["entries"][0]["id"])
    sheet = remove_entry(db, actor="sam", timesheet_id=sid, entry_id=entry_id)
    assert sheet["total_minutes"] == 0
    with pytest.raises(Exception) as caught:
        remove_entry(db, actor="sam", timesheet_id=sid, entry_id=entry_id)
    assert getattr(caught.value, "code", "") == "timesheet_entry_not_found"


def test_job_linked_entry_rules(db: Database) -> None:
    from standfast.catalogue import create_customer
    from standfast.jobs import schedule_job

    member_id = _member(db)
    customer = create_customer(db, actor="sam", name="Acme")
    with db.read() as conn:
        crew_id = conn.execute("SELECT crew_id FROM crew_members WHERE id = ?", (member_id,))
        crew_id = int(crew_id.fetchone()["crew_id"])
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
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    # Unlinked worked time that day warns, naming the job.
    sheet = add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=30)
    assert sheet["warnings"] and job["reference"] in sheet["warnings"][0]
    # Linked beyond the 120-minute diary duration is refused.
    with pytest.raises(ConflictError) as caught:
        add_entry(
            db,
            actor="sam",
            timesheet_id=sid,
            entry_date=MONDAY,
            minutes=121,
            job_id=int(job["id"]),
        )
    assert caught.value.code == "timesheet_job_minutes_exceeded"
    sheet = add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=MONDAY,
        minutes=120,
        job_id=int(job["id"]),
    )
    assert sheet["warnings"] == []
    # Wrong date for the job is refused.
    with pytest.raises(ValidationError):
        add_entry(
            db,
            actor="sam",
            timesheet_id=sid,
            entry_date=date(2026, 12, 22),
            minutes=10,
            job_id=int(job["id"]),
        )
