"""Roster versus jobs and approved leave."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.jobs import schedule_job
from standfast.roster import apply_rotation, create_pattern, create_period
from standfast.roster_reports import roster_conflicts
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, list_members

MON = date(2027, 1, 4)
SUN = date(2027, 1, 10)


def _setup(db: Database, actor: str) -> tuple[int, int, int]:
    crew = create_crew(db, actor=actor, name="Crew A")
    add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2000)
    member = list_members(db, crew_id=int(crew["id"]))[0]
    pattern = create_pattern(
        db,
        actor=actor,
        code="DAY",
        name="Day",
        start_time="07:00",
        end_time="17:00",
        break_minutes=60,
    )
    period = create_period(db, actor=actor, name="Week 1", starts_on=MON, ends_on=SUN)
    apply_rotation(
        db,
        actor=actor,
        period_id=int(period["id"]),
        member_id=int(member["id"]),
        pattern_id=int(pattern["id"]),
        starts_on=MON,
        work_days=5,
        rest_days=2,
    )
    return int(crew["id"]), int(member["id"]), int(period["id"])


def test_rest_day_and_outside_shift_conflicts(db: Database, actor: str) -> None:
    crew_id, _member_id, period_id = _setup(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    # Saturday is a rostered rest day
    schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2027, 1, 9),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    # Monday job starts before the shift
    schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=MON,
        start_time="06:00",
        end_time="08:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    # Tuesday job inside the shift is fine
    schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2027, 1, 5),
        start_time="08:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
        crew_id=crew_id,
    )
    result = roster_conflicts(db, period_id)
    assert result["conflict_count"] == 2
    kinds = {(c["date"], c["kind"]) for c in result["conflicts"]}
    assert kinds == {
        ("2027-01-04", "outside_shift"),
        ("2027-01-09", "rest_day_job"),
    }


def test_leave_overlap_conflict(db: Database, actor: str) -> None:
    _crew_id, member_id, period_id = _setup(db, actor)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO leave_records (member_id, kind, starts_on, ends_on, status,"
            " requested_by, decided_by, created_at) VALUES (?, 'holiday',"
            " '2027-01-06', '2027-01-07', 'approved', ?, 'pat',"
            " '2026-12-27T00:00:00+00:00')",
            (member_id, actor),
        )
    result = roster_conflicts(db, period_id)
    assert result["conflict_count"] == 2
    assert {c["kind"] for c in result["conflicts"]} == {"leave_overlap"}
    assert {c["date"] for c in result["conflicts"]} == {"2027-01-06", "2027-01-07"}
