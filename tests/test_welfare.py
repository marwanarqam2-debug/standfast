"""Crew welfare: fatigue arithmetic, segregation, near misses."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.timesheets import add_entry, create_timesheet
from standfast.welfare import (
    add_welfare_action,
    cancel_welfare_action,
    cancel_welfare_check,
    complete_welfare_action,
    complete_welfare_check,
    fatigue_band,
    get_welfare_check,
    list_welfare_checks,
    run_welfare_check,
)
from standfast.welfare_near_miss import (
    get_near_miss,
    list_near_misses,
    log_near_miss,
    review_near_miss,
)
from standfast.welfare_reports import welfare_summary
from standfast.workforce import add_crew_member, create_crew

END = date(2026, 12, 27)  # a Sunday; window 2026-11-30..12-27


@pytest.fixture
def member(db: Database, actor: str) -> dict:
    crew = create_crew(db, actor=actor, name="Alpha")
    return add_crew_member(
        db, actor=actor, crew_id=int(crew["id"]), name="Pat Scaffolder", hourly_rate_cents=2500
    )


def _work(
    db: Database,
    actor: str,
    member_id: int,
    entries: list[tuple[date, int, str]],
) -> None:
    sheets: dict[date, int] = {}
    for day, minutes, kind in entries:
        monday = day - timedelta(days=day.weekday())
        if monday not in sheets:
            sheet = create_timesheet(db, actor=actor, member_id=member_id, week_start=monday)
            sheets[monday] = int(sheet["id"])
        add_entry(
            db,
            actor=actor,
            timesheet_id=sheets[monday],
            entry_date=day,
            minutes=minutes,
            kind=kind,
        )


def test_fatigue_band_exact_thresholds() -> None:
    base = dict(
        overtime_minutes=0,
        window_days=28,
        rest_days=8,
        longest_streak_days=5,
        watch_weekly=2880,
        high_weekly=3600,
        max_streak=6,
    )
    # 11519 minutes over 28 days averages just under 2880/week.
    assert fatigue_band(worked_minutes=11519, **base)[0] == "ok"
    assert fatigue_band(worked_minutes=11520, **base)[0] == "watch"
    assert fatigue_band(worked_minutes=14400, **base)[0] == "high"
    assert fatigue_band(worked_minutes=100, **{**base, "longest_streak_days": 7})[0] == "watch"
    assert fatigue_band(worked_minutes=100, **{**base, "longest_streak_days": 9})[0] == "high"
    assert fatigue_band(worked_minutes=100, **{**base, "rest_days": 0})[0] == "high"
    overtime = fatigue_band(worked_minutes=1000, **{**base, "overtime_minutes": 251})
    assert overtime[0] == "watch"
    assert fatigue_band(worked_minutes=1000, **{**base, "overtime_minutes": 250})[0] == "ok"


def test_check_snapshots_window_and_band(db: Database, actor: str, member: dict) -> None:
    days = [date(2026, 11, 30) + timedelta(days=i) for i in range(20)]
    _work(
        db,
        actor,
        int(member["id"]),
        [(day, 480, "standard") for day in days]
        + [(date(2026, 12, 21), 120, "overtime"), (date(2026, 12, 22), 480, "sick")],
    )
    check = run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)
    assert check["reference"].startswith("WEL-")
    assert check["worked_minutes"] == 20 * 480 + 120
    assert check["overtime_minutes"] == 120
    assert check["days_worked"] == 21
    assert check["rest_days"] == 7
    assert check["longest_streak_days"] == 20
    assert check["fatigue_band"] == "high"
    assert check["fatigue_reasons"]
    assert check["weekly_minutes_exact"] == "2430/1"
    with pytest.raises(ConflictError):
        run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)


def test_check_ok_band_and_listing(db: Database, actor: str, member: dict) -> None:
    _work(
        db,
        actor,
        int(member["id"]),
        [(date(2026, 12, 21), 480, "standard"), (date(2026, 12, 22), 480, "standard")],
    )
    check = run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)
    assert check["fatigue_band"] == "ok"
    assert check["overtime_share_bp"] == 0
    assert [row["id"] for row in list_welfare_checks(db, band="ok")] == [check["id"]]
    assert list_welfare_checks(db, band="high") == []
    with pytest.raises(ValidationError):
        list_welfare_checks(db, band="extreme")
    with pytest.raises(ValidationError):
        run_welfare_check(db, actor=actor, member_id=int(member["id"]), window_days=0)
    with pytest.raises(ValidationError):
        run_welfare_check(db, actor=actor, member_id=int(member["id"]), window_days=400)


def test_actions_segregated_and_block_completion(db: Database, actor: str, member: dict) -> None:
    check = run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)
    action = add_welfare_action(
        db,
        actor=actor,
        check_id=int(check["id"]),
        kind="rest_day",
        description="two rest days before next erection",
        owner="Pat Scaffolder",
        due_on=date(2027, 1, 5),
    )
    with pytest.raises(StateError):
        complete_welfare_check(db, actor="bea", check_id=int(check["id"]))
    with pytest.raises(ValidationError):
        complete_welfare_action(db, actor=actor, action_id=int(action["id"]), evidence="done")
    done = complete_welfare_action(
        db, actor="bea", action_id=int(action["id"]), evidence="roster shows rest days"
    )
    assert done["status"] == "done"
    with pytest.raises(ValidationError):
        complete_welfare_check(db, actor=actor, check_id=int(check["id"]))
    completed = complete_welfare_check(db, actor="bea", check_id=int(check["id"]))
    assert completed["status"] == "completed"
    assert get_welfare_check(db, int(check["id"]))["actions"][0]["status"] == "done"
    with pytest.raises(StateError):
        add_welfare_action(
            db,
            actor=actor,
            check_id=int(check["id"]),
            kind="other",
            description="late",
            owner="Pat",
            due_on=date(2027, 1, 6),
        )


def test_cancel_paths(db: Database, actor: str, member: dict) -> None:
    check = run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)
    action = add_welfare_action(
        db,
        actor=actor,
        check_id=int(check["id"]),
        kind="training",
        description="fatigue awareness",
        owner="Pat",
        due_on=date(2027, 1, 5),
    )
    assert (
        cancel_welfare_action(db, actor=actor, action_id=int(action["id"]), reason="dup")["status"]
        == "cancelled"
    )
    assert (
        cancel_welfare_check(db, actor=actor, check_id=int(check["id"]), reason="wrong member")[
            "status"
        ]
        == "cancelled"
    )


def test_near_miss_review_segregated(db: Database, actor: str, member: dict) -> None:
    near = log_near_miss(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 20),
        category="falling_object",
        severity="high",
        description="coupler dropped two lifts, nobody below",
        member_id=int(member["id"]),
        immediate_action="exclusion zone widened",
    )
    assert near["reference"].startswith("NM-")
    with pytest.raises(ValidationError):
        review_near_miss(db, actor=actor, near_miss_id=int(near["id"]), review_notes="fine")
    reviewed = review_near_miss(
        db, actor="bea", near_miss_id=int(near["id"]), review_notes="tool tethers issued"
    )
    assert reviewed["status"] == "reviewed"
    closed = review_near_miss(
        db,
        actor="bea",
        near_miss_id=int(near["id"]),
        review_notes="tethers in use, verified on site",
        close=True,
    )
    assert closed["status"] == "closed"
    assert get_near_miss(db, int(near["id"]))["member_name"] == "Pat Scaffolder"
    assert list_near_misses(db, severity="high")[0]["id"] == near["id"]
    with pytest.raises(ValidationError):
        log_near_miss(
            db,
            actor=actor,
            occurred_on=END,
            category="act_of_god",
            severity="low",
            description="x",
        )


def test_welfare_summary(db: Database, actor: str, member: dict) -> None:
    summary = welfare_summary(db, as_of=END)
    assert summary["members_unchecked_90_days"] == 1
    assert summary["bands"] == {"ok": 0, "watch": 0, "high": 0}
    run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=END)
    summary = welfare_summary(db, as_of=END)
    assert summary["checks"]["open"] == 1
    assert summary["bands"]["ok"] == 1
    assert summary["members_unchecked_90_days"] == 0
